"""Every TLA+ lint rejects its exemplar and accepts the clean control.

Exemplars under fixtures/corpus/ are complete specs, one per lint; lints with no exemplar
there use a broken variant of the clean control, built in the test.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import write_tla
from deixon_engine.checker.tlc import run_tlc
from deixon_engine.lints import tla as T
from deixon_engine.tla.cfg import load_cfg, read_cfg
from deixon_engine.tla.text import load_module, read_module

CORPUS_EXEMPLARS = ["TLA-CONSTRAINT", "TLA-DEADLOCK-OFF", "TLA-UNGUARDED-STUTTER", "TLA-ORPHAN", "TLA-FROZEN",
                    "TLA-UNBOUNDED", "TLA-NO-TYPE-INVARIANT", "TLA-INIT-ONLY"]


def codes(findings):
    return {f.code for f in findings}


@pytest.mark.parametrize("code", CORPUS_EXEMPLARS)
def test_corpus_exemplar_is_rejected(fix, code):
    d = fix / "corpus" / code
    assert code in codes(T.lint_static(load_module(d / "spec.tla"), load_cfg(d / "spec.cfg")))


@pytest.fixture
def clean(fix):
    return (fix / "clean" / "Reservation.tla").read_text(), (fix / "clean" / "Reservation.cfg").read_text()


def test_clean_control_passes_every_static_lint(fix):
    mod, cfg = load_module(fix / "clean" / "Reservation.tla"), load_cfg(fix / "clean" / "Reservation.cfg")
    sentences = {"R1": "Every unit of stock is either on the shelf or reserved, never both and never lost.",
                 "R2": "Once every unit is reserved the reservation run is eventually closed."}
    assert T.lint_static(mod, cfg, requirement_ids={"R1", "R2"},
                         code_symbols={"InventoryService.reserve", "InventoryService.close"},
                         sentences=sentences) == []


def test_clean_control_passes_every_run_lint(fix):
    mod, cfg = load_module(fix / "clean" / "Reservation.tla"), load_cfg(fix / "clean" / "Reservation.cfg")
    run = run_tlc(fix / "clean" / "Reservation.tla", fix / "clean" / "Reservation.cfg", timeout=120)
    assert run.outcome == "clean"
    assert T.lint_run(run, mod, cfg) == []


def _lint(module_text, cfg_text, **kw):
    return codes(T.lint_static(read_module(module_text), read_cfg(cfg_text), **kw))


def test_assume_anchor_must_resolve_to_one_line_in_the_named_callee(tmp_path):
    root = tmp_path / "app"
    pkg = root / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "mod.py").write_text("class C:\n    def f(self):\n        return 1\n    def g(self):\n        return 2\n")
    cfg = read_cfg("SPECIFICATION Spec\n")

    def codes(text):
        return codes_of(T.lint_assume_tags(read_module(text), cfg, code_root=root))

    def codes_of(findings):
        return {f.code for f in findings}

    good = ("---- MODULE M ----\nVARIABLES x\nInit == x = 0\n"
            "\\* @assume pkg.mod.C.f: Iface @ pkg/mod.py: def f within C.f\nA == x' = 1\n====\n")
    assert codes(good) == set()
    # shape only checks with no code at hand, like @at
    assert T.lint_assume_tags(read_module(good), cfg, code_root=None) == []
    # an anchor that names no line refuses
    lost = good.replace("def f", "def nowhere")
    assert codes(lost) == {"TAG-ASSUME-UNRESOLVED"}
    # an anchor in another function refuses: it does not name the callee
    wrong = good.replace("within C.f", "within C.g")
    assert codes(wrong) == {"TAG-ASSUME-UNRESOLVED"}
    # a callee that is not dotted refuses on form, before any anchor
    undotted = good.replace("pkg.mod.C.f", "f")
    assert codes(undotted) == {"TAG-ASSUME-CALLEE"}
    # no '@' separator: the tag could not be read
    noanchor = good.replace(" @ pkg/mod.py: def f within C.f", "")
    assert codes(noanchor) == {"TAG-ASSUME-FORM"}
    # an @assume in the VARIABLES block annotates the variable, not a step: misplaced
    misplaced = ("---- MODULE M ----\nVARIABLES x\n"
                 "\\* @assume pkg.mod.C.f: Iface @ pkg/mod.py: def f within C.f\nA == x' = 1\n====\n")
    assert "TAG-ASSUME-MISPLACED" in codes(misplaced)
    # through lint_static, with the index: an anchor outside the named callee is refused
    from deixon_engine.index.python import build_index
    ix = build_index(root)
    outside = read_module(good.replace("def f within C.f", "def g within C.g"))
    assert "TAG-ASSUME-WRONG-CALLEE" in codes_of(T.lint_assume_tags(outside, cfg, code_root=root, code_index=ix))


def test_no_obligation(clean):
    m, c = clean
    assert "TLA-NO-OBLIGATION" in _lint(m, "SPECIFICATION Spec\nCONSTANT MaxStock = 3\n")


def test_bound_constant_without_value(clean):
    m, c = clean
    assert "TLA-BOUND-UNSET" in _lint(m, c.replace("CONSTANT MaxStock = 3\n", ""))


def test_bound_constant_guarding_nothing(clean):
    m, c = clean
    m2 = m.replace("\\* @bound MaxStock reserved", "\\* @bound MaxStock reserved\n\\* @bound Unused stock") \
          .replace("CONSTANT MaxStock", "CONSTANT MaxStock, Unused")
    assert "TLA-BOUND-UNGUARDED" in _lint(m2, c + "CONSTANT Unused = 2\n")


def test_bound_constant_in_if_condition_counts_as_guarded(clean):
    """``IF gWrites < MaxWrites`` bounds the branch even though the IF
    sits nested with primed branches, so no TLA-BOUND-UNGUARDED."""
    m, c = clean
    m2 = m.replace("Reserve == /\\ reserved < MaxStock\n           /\\ reserved' = reserved + 1\n"
                   "           /\\ stock' = stock - 1\n           /\\ UNCHANGED done",
                   "Reserve == /\\ IF reserved < MaxStock THEN /\\ reserved' = reserved + 1\n"
                   "                                            /\\ stock' = stock - 1\n"
                   "                                         ELSE UNCHANGED <<reserved, stock>>\n"
                   "           /\\ UNCHANGED done")
    m2 = m2.replace("Finish == /\\ reserved = MaxStock", "Finish == /\\ reserved = 10")
    assert m2 != m
    assert "TLA-BOUND-UNGUARDED" not in _lint(m2, c)
    assert _lint(m2, c) == _lint(m, c)


def test_bound_constant_in_if_branch_still_unguarded(clean):
    """The bound must guard (appear in the condition), not merely sit in a branch."""
    m, c = clean
    m2 = m.replace("Reserve == /\\ reserved < MaxStock\n           /\\ reserved' = reserved + 1\n"
                   "           /\\ stock' = stock - 1\n           /\\ UNCHANGED done",
                   "Reserve == /\\ IF reserved < 10 THEN /\\ reserved' = reserved + 1\n"
                   "                                      /\\ stock' = MaxStock - reserved\n"
                   "                                   ELSE UNCHANGED <<reserved, stock>>\n"
                   "           /\\ UNCHANGED done")
    m2 = m2.replace("Finish == /\\ reserved = MaxStock", "Finish == /\\ reserved = 10")
    assert m2 != m
    assert "TLA-BOUND-UNGUARDED" in _lint(m2, c)


def test_tag_requirement_unknown(clean):
    m, c = clean
    assert "TAG-REQ-UNKNOWN" in _lint(m, c, requirement_ids={"R1"})


def test_tag_requirement_on_undeclared_definition(clean):
    m, c = clean
    assert "TAG-REQ-UNDECLARED" in _lint(m, c.replace("INVARIANT Conserved\n", ""))


def test_tag_code_by_line_number(clean):
    m, c = clean
    assert "TAG-CODE-LINE" in _lint(m.replace("@code InventoryService.reserve", "@code inventory.go:112"), c)


def test_tag_code_symbol_unknown(clean):
    m, c = clean
    assert "TAG-CODE-UNKNOWN" in _lint(m, c, code_symbols={"InventoryService.reserve"})


def test_comment_copying_a_requirement_sentence(clean):
    m, c = clean
    sentence = "Every unit of stock is either on the shelf or reserved, never both and never lost."
    m2 = m.replace("\\* @req R1", f"\\* @req R1\n\\* {sentence}")
    assert "TAG-COPIED-SENTENCE" in _lint(m2, c, sentences={"R1": sentence})


def test_one_state_run(tmp_path, clean):
    m, c = clean
    m2 = m.replace("Init == stock = MaxStock", "Init == stock = MaxStock /\\ MaxStock = 99")
    mp, cp = write_tla(tmp_path, "Reservation", m2, c)
    run = run_tlc(mp, cp, timeout=120)
    assert "TLA-ONE-STATE" in codes(T.lint_run(run, load_module(mp), load_cfg(cp)))


def test_dead_action(tmp_path, clean):
    m, c = clean
    m2 = m.replace("Next == Reserve \\/ Finish \\/ Done", "Refill == stock > MaxStock /\\ stock' = stock /\\ UNCHANGED <<reserved, done>>\n\nNext == Reserve \\/ Finish \\/ Done \\/ Refill")
    mp, cp = write_tla(tmp_path, "Reservation", m2, c)
    run = run_tlc(mp, cp, timeout=120)
    assert run.coverage.get("Refill") == (0, 0)
    assert "TLA-DEAD-ACTION" in codes(T.lint_run(run, load_module(mp), load_cfg(cp)))


def test_state_predicate_declared_as_property_is_not_temporally_checked(tmp_path, clean):
    m, c = clean
    mp, cp = write_tla(tmp_path, "Reservation", m, c.replace("PROPERTY EventuallyClosed", "PROPERTY Conserved"))
    run = run_tlc(mp, cp, timeout=120)
    assert "TLA-TEMPORAL-UNCHECKED" in codes(T.lint_run(run, load_module(mp), load_cfg(cp)))


# TLC checks a [][A]_v property as an implied action in the safety search and prints no
# implied-temporal line for it, so the lint must not ask for one.
_BOX = {"ReservedNeverDrops": "[][reserved' >= reserved]_vars",      # holds
        "ReservedNeverGrows": "[][reserved' <= reserved]_vars"}      # fails at the first Reserve


def _with_property(tmp_path, clean, *names):
    m, c = clean
    defs = "".join(f"{n} == {_BOX[n]}\n\n" for n in names if n in _BOX)
    m2 = m.replace("====", defs + "====")
    props = "".join(f"PROPERTY {n}\n" for n in names)
    return write_tla(tmp_path, "Reservation", m2, c.replace("PROPERTY EventuallyClosed\n", props))


def test_is_box_action_takes_exactly_one_box_action_term():
    for body in ("[][reserved' >= reserved]_vars", "[] [ x' = x ]_<<x, y>>",
                 "[][\\A e \\in S : f'[e] \\in {1, 2}]_vars", "\n  [][[a |-> 1].a = 1]_vars\n"):
        assert T.is_box_action(body), body
    for body in ("<>done", "stock + reserved = MaxStock", "[][A]_vars /\\ <>P", "[]P",
                 "[][A]_vars \\/ X", "WF_vars(A)", "[][A]_vars /\\ [][B]_vars", "[][A", ""):
        assert not T.is_box_action(body), body


def test_a_box_action_property_needs_no_implied_temporal_line(tmp_path, clean):
    mp, cp = _with_property(tmp_path, clean, "ReservedNeverDrops")
    run = run_tlc(mp, cp, timeout=120)
    assert run.outcome == "clean" and not run.implied_temporal_checked   # TLC prints none for it
    assert "TLA-TEMPORAL-UNCHECKED" not in codes(T.lint_run(run, load_module(mp), load_cfg(cp)))


def test_tlc_really_checks_a_box_action_property(tmp_path, clean):
    # the exemption rests on this: a box-action property that fails is reported, not passed silently
    mp, cp = _with_property(tmp_path, clean, "ReservedNeverGrows")
    run = run_tlc(mp, cp, timeout=120)
    assert run.outcome == "property" and run.violated == "ReservedNeverGrows" and run.trace


def test_a_state_predicate_beside_a_box_action_property_still_fires_and_is_named(tmp_path, clean):
    mp, cp = _with_property(tmp_path, clean, "ReservedNeverDrops", "Conserved")
    run = run_tlc(mp, cp, timeout=120)
    [f] = [f for f in T.lint_run(run, load_module(mp), load_cfg(cp)) if f.code == "TLA-TEMPORAL-UNCHECKED"]
    assert "properties Conserved but" in f.message and "ReservedNeverDrops" not in f.message


def test_the_loans_spec_is_no_longer_refused(fix):
    d = fix.parent.parent / "tests" / "fixtures" / "loans"
    run = run_tlc(d / "Loans.tla", d / "Loans.cfg", timeout=120)
    assert run.outcome == "clean"
    assert "TLA-TEMPORAL-UNCHECKED" not in codes(T.lint_run(run, load_module(d / "Loans.tla"),
                                                                 load_cfg(d / "Loans.cfg")))

# The TLA-PHANTOM-RESET lint and its 4 tests were removed: on 9 real specs it gave only false positives
# (see the removal note in lints/tla.py). TLA-PHANTOM-CAUSALITY covers the gap with kind + flow gates: the
# false-positive shapes (a poll drain, signal handlers, a string lifecycle, a pc-flow with v>0) stay silent.


_PH2 = """---- MODULE Phantom2 ----
EXTENDS Naturals
VARIABLES sent, queries, pc
vars == <<sent, queries, pc>>
{init}
\\* @origin agent
\\* @code node.Node._send_query
Query == {query}
\\* @origin agent
\\* @code node.Node._tally
Tally == /\\ queries' = queries + sent /\\ UNCHANGED pc
\\* @origin agent
\\* @code {code}
HandleResp == {body} /\\ pc' = {exit}
Next == Query \\/ Tally \\/ HandleResp
Spec == Init /\\ [][Next]_vars
====
"""
_PH2_C = "SPECIFICATION Spec\n"
_PH2_INIT = 'Init == /\\ sent = 0 /\\ queries = 0 /\\ pc = "query"'
_PH2_QUERY = '/\\ pc = "query" /\\ sent\' = sent + 1 /\\ pc\' = "handle"'


def _ph2(body, query=_PH2_QUERY, init=_PH2_INIT, code="node.Node._handle_response", exit='"done"'):
    return _PH2.format(body=body, query=query, init=init, code=code, exit=exit)


def test_phantom_causality_fires_on_unguarded_numeric_handler_reset():
    m = _ph2('/\\ pc = "handle" /\\ queries\' = 0')
    assert "TLA-PHANTOM-CAUSALITY" in _lint(m, _PH2_C)


def test_phantom_causality_silent_on_boolean_flag():
    m = _ph2('/\\ pc = "handle" /\\ queries\' = 0').replace(
        "HandleResp == /\\ pc = \"handle\" /\\ queries' = 0",
        "HandleResp == /\\ pc = \"handle\" /\\ queries' = FALSE")
    assert "TLA-PHANTOM-CAUSALITY" not in _lint(m, _PH2_C)


def test_phantom_causality_silent_on_string_lifecycle():
    m = _ph2('/\\ pc = "handle" /\\ queries\' = 0').replace("queries' = 0", 'queries\' = "IDLE"')
    assert "TLA-PHANTOM-CAUSALITY" not in _lint(m, _PH2_C)


def test_phantom_causality_silent_on_set_drain():
    m = _ph2('/\\ pc = "handle" /\\ queries\' = 0').replace("queries' = 0", "queries' = {}")
    assert "TLA-PHANTOM-CAUSALITY" not in _lint(m, _PH2_C)


def test_phantom_causality_silent_on_var_var_guard():
    m = _ph2('/\\ pc = "handle" /\\ sent > queries /\\ queries\' = 0')
    assert "TLA-PHANTOM-CAUSALITY" not in _lint(m, _PH2_C)


def test_phantom_causality_silent_on_positive_lower_bound_guard():
    m = _ph2('/\\ pc = "handle" /\\ queries > 0 /\\ queries\' = 0')
    assert "TLA-PHANTOM-CAUSALITY" not in _lint(m, _PH2_C)


def test_phantom_causality_fires_on_trivial_nonnegativity_guard():
    m = _ph2('/\\ pc = "handle" /\\ queries >= 0 /\\ queries\' = 0')
    assert "TLA-PHANTOM-CAUSALITY" in _lint(m, _PH2_C)


def test_phantom_causality_silent_when_pc_label_entered_only_by_incrementer():
    q = '/\\ pc = "query" /\\ sent\' = sent + 1 /\\ queries\' = queries + 1 /\\ pc\' = "handle"'
    m = _ph2('/\\ pc = "handle" /\\ queries\' = 0', query=q)
    assert "TLA-PHANTOM-CAUSALITY" not in _lint(m, _PH2_C)


def test_phantom_causality_fires_when_handler_reenters_its_own_label():
    q = '/\\ pc = "query" /\\ sent\' = sent + 1 /\\ queries\' = queries + 1 /\\ pc\' = "handle"'
    m = _ph2('/\\ pc = "handle" /\\ queries\' = 0', query=q, exit='"handle"')
    assert "TLA-PHANTOM-CAUSALITY" in _lint(m, _PH2_C)


def test_phantom_causality_fires_on_init_label_despite_incrementing_enterer():
    q = '/\\ pc = "query" /\\ sent\' = sent + 1 /\\ queries\' = queries + 1 /\\ pc\' = "handle"'
    i = 'Init == /\\ sent = 0 /\\ queries = 0 /\\ pc = "handle"'
    m = _ph2('/\\ pc = "handle" /\\ queries\' = 0', query=q, init=i)
    assert "TLA-PHANTOM-CAUSALITY" in _lint(m, _PH2_C)


def _sig_code(tmp_path, body):
    d = tmp_path / "pkgx"
    d.mkdir()
    (d / "mody.py").write_text("import signal\n\n\nclass Arbiter:\n%s\n" % body)
    return tmp_path


def test_phantom_causality_silent_for_signal_installed_handler(tmp_path):
    root = _sig_code(tmp_path, "    def init(self):\n        signal.signal(signal.SIGWINCH, self.handle_winch)\n\n"
                               "    def handle_winch(self):\n        self.num_workers = 0\n")
    m = _ph2('/\\ pc = "handle" /\\ queries\' = 0', code="pkgx.mody.Arbiter.handle_winch")
    assert "TLA-PHANTOM-CAUSALITY" not in _lint(m, _PH2_C, code_root=root)


def test_phantom_causality_silent_for_signal_dispatched_handler(tmp_path):
    root = _sig_code(tmp_path, "    def init(self):\n        signal.signal(signal.SIGWINCH, self.signal)\n\n"
                               "    def signal(self, sig, frame):\n        handler = getattr(self, \"handle_%s\" % sig, None)\n\n"
                               "    def handle_winch(self):\n        self.num_workers = 0\n")
    m = _ph2('/\\ pc = "handle" /\\ queries\' = 0', code="pkgx.mody.Arbiter.handle_winch")
    assert "TLA-PHANTOM-CAUSALITY" not in _lint(m, _PH2_C, code_root=root)


def test_phantom_causality_fires_for_message_registered_handler(tmp_path):
    d = tmp_path / "pkgx"
    d.mkdir()
    (d / "mody.py").write_text("class Node:\n    def start(self):\n"
                               "        self.serial.register_response(self._handle_clock, 'clock')\n\n"
                               "    def _handle_clock(self, params):\n        self.queries_pending = 0\n")
    m = _ph2('/\\ pc = "handle" /\\ queries\' = 0', code="pkgx.mody.Node._handle_clock")
    assert "TLA-PHANTOM-CAUSALITY" in _lint(m, _PH2_C, code_root=tmp_path)


def test_phantom_causality_fires_without_code_for_signal_shaped_action():
    # degraded mode, documented: with no code the signal gate cannot run, so the model-shape
    # rules decide alone (a signal-shaped action fires; code presence is what exempts it)
    m = _ph2('/\\ pc = "handle" /\\ queries\' = 0', code="pkgx.mody.Arbiter.handle_winch")
    assert "TLA-PHANTOM-CAUSALITY" in _lint(m, _PH2_C)


# ---------------------------------------------------------------- rule 12: mutation replay

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

MUTATIONS = {
    "assume-anchor-never-resolved": (
        "lints/tla.py",
        '                line = resolve_point(root, a.at.file, a.at.fragment, within=a.at.within,\n'
        '                                     occurrence=a.at.occurrence)\n',
        '                line = 1  # mutation: the @assume anchor is taken on faith, never resolved to one line\n',
        "test_assume_anchor_must_resolve_to_one_line_in_the_named_callee",
    ),
    "phantom-reset-never-counted": (
        "lints/tla.py",
        '            if m and m.group(2).isdigit():\n',
        '            if False:  # mutation: numeric resets are never counted, so no phantom is reported\n',
        "test_phantom_causality_fires_on_unguarded_numeric_handler_reset",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"assume-anchor-never-resolved", "phantom-reset-never-counted"}
    assert len(MUTATIONS) == 2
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
    """Each row fails its named test; an unpatched copy passes every named test."""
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
