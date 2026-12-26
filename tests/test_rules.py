"""GOVERNANCE.md Rules 1 and 2, as tests: every function that raises a refusal has a test that calls it inside
``pytest.raises``.
"""

import ast
import shutil
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "deixon_engine"
TESTS = ROOT / "tests"


def refusal_classes(sources: list[str]) -> set[str]:
    """``Refusal`` and every class defined in the sources that subclasses it, transitively.

    Computed rather than listed: a hand-kept list missed AnswerRefused and would miss
    every refusal added later, which is the gap Rule 2 exists to close.
    """
    bases: dict[str, set[str]] = {}
    for s in sources:
        for node in ast.walk(ast.parse(s)):
            if isinstance(node, ast.ClassDef):
                bases[node.name] = {b.id if isinstance(b, ast.Name) else getattr(b, "attr", "") for b in node.bases}
    found = {"Refusal"}
    changed = True
    while changed:
        changed = False
        for cls, bs in bases.items():
            if cls not in found and bs & found:
                found.add(cls)
                changed = True
    return found


REFUSALS = refusal_classes([p.read_text(errors="replace") for p in SRC.rglob("*.py")])


def refusing_functions(source: str) -> set[str]:
    """Names of functions whose own body raises a refusal."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Raise) and sub.exc is not None:
                    call = sub.exc.func if isinstance(sub.exc, ast.Call) else sub.exc
                    name = call.id if isinstance(call, ast.Name) else getattr(call, "attr", "")
                    if name in REFUSALS:
                        found.add(node.name)
    return found


def names_tested_under_raises(test_source: str) -> set[str]:
    """Names called inside any ``with pytest.raises(...)`` block."""
    names = set()
    for node in ast.walk(ast.parse(test_source)):
        if isinstance(node, ast.With) and any(
                isinstance(i.context_expr, ast.Call) and getattr(i.context_expr.func, "attr", "") == "raises"
                for i in node.items):
            for sub in ast.walk(ast.Module(body=node.body, type_ignores=[])):
                if isinstance(sub, ast.Call):
                    f = sub.func
                    names.add(f.id if isinstance(f, ast.Name) else getattr(f, "attr", ""))
    return names


def untested_refusals(src_sources: list[str], test_sources: list[str]) -> set[str]:
    raising = set().union(*(refusing_functions(s) for s in src_sources)) if src_sources else set()
    tested = set().union(*(names_tested_under_raises(s) for s in test_sources)) if test_sources else set()
    # a refusal raised by a helper counts as tested when a test drives it through any caller
    # that the helper's module exposes; keep the rule strict: the function itself is named.
    return raising - tested


def test_every_refusal_has_a_negative_test():
    src = [p.read_text(errors="replace") for p in SRC.rglob("*.py")]
    tests = [p.read_text(errors="replace") for p in TESTS.rglob("test_*.py")]
    missing = untested_refusals(src, tests)
    assert not missing, f"functions that refuse but have no test inside pytest.raises: {sorted(missing)}"


def test_refusal_classes_are_found_transitively():
    src = "class Refusal(Exception): pass\nclass A(Refusal): pass\nclass B(A): pass\nclass C(Exception): pass\n"
    assert refusal_classes([src]) == {"Refusal", "A", "B"}
    assert {"AnswerRefused", "LintRejected", "OverconstrainedModel"} <= REFUSALS


def test_the_refusal_check_fires_on_an_untested_gate():
    src = "from x import Refusal\ndef gate(a):\n    if a:\n        raise Refusal('no')\n"
    assert untested_refusals([src], ["def test_other():\n    pass\n"]) == {"gate"}
    tested = "import pytest\ndef test_gate():\n    with pytest.raises(Refusal):\n        gate(1)\n"
    assert untested_refusals([src], [tested]) == set()


def test_no_third_party_jars_in_the_tree():
    for jar in ("tla2tools.jar", "alloy.jar"):
        assert not (SRC / "tools" / jar).exists(), f"{jar} must be fetched, not committed"


def test_tool_manifest_pins_url_hash_and_license():
    import yaml
    man = yaml.safe_load((SRC / "tools" / "jars.yaml").read_text())
    assert set(man) == {"tla2tools.jar", "alloy.jar", "apalache.tgz"}
    for tool, e in man.items():
        assert e["url"].startswith("https://github.com/"), tool
        if "mirror" in e:               # the mirror is this project's own release, never a third party
            assert e["mirror"].startswith("https://github.com/deixon-dev/deixon/releases/download/"), tool
        if "mirror_api" in e:         # the same asset by id, for authenticated fetches
            assert e["mirror_api"].startswith("https://api.github.com/repos/deixon-dev/deixon/releases/assets/"), tool
        assert len(e["sha256"]) == 64 and all(c in "0123456789abcdef" for c in e["sha256"]), tool
        assert e["license"] and e["version"], tool


def sh_syntax_ok(path: Path) -> bool:
    """``sh -n`` accepts the file: the MCP launcher must stay POSIX sh (``.mcp.json`` runs it directly)."""
    import subprocess
    return subprocess.run(["sh", "-n", str(path)], capture_output=True).returncode == 0


def test_the_mcp_launcher_is_posix_clean_executable_and_crlf_free():
    shim = ROOT / "tools" / "deixon-mcp.sh"
    assert sh_syntax_ok(shim)
    assert shim.stat().st_mode & 0o111, "the launcher must stay executable"
    assert b"\r" not in shim.read_bytes(), "CRLF breaks the shebang line"


def test_the_shell_syntax_check_fires(tmp_path):
    bad = tmp_path / "bad.sh"
    bad.write_text("#!/bin/sh\nif [ ; then\n")
    assert not sh_syntax_ok(bad)
    good = tmp_path / "good.sh"
    good.write_text("#!/bin/sh\necho hi\n")
    assert sh_syntax_ok(good)


def test_registered_tools_include_the_workflow_gates():
    """A dropped @server.tool() decorator silently unregisters a tool (staging
    corruption left workflow_done unregistered: e60134a): the entries and
    gates must be registered."""
    from deixon_engine.mcp.server import build_server
    tools = build_server()._tool_manager._tools
    for name in ("begin_run", "check_binding", "export_handoff", "drift_check",
                 "workflow_done", "carry_properties", "accept_recovered", "drop_recovered",
                 "recover_requirements", "review_diff", "review_commits", "golden_review",
                 "golden_approve", "golden_run", "refine_done", "done_check"):
        assert name in tools


# ----------------------------------------------------------------- Rule 1: every skill MUST pairs with a refusal
# (GOVERNANCE.md Rule 1: a MUST is a must-do, and it is also checked.)
#
# Each UPPERCASE-MUST sentence in src/deixon_engine/skills/ either names code
# that fails on breach (checked_by: dotted path of a function that raises, or a
# tool without the parameter that would express the breach) or carries an
# explicit exemption reason. Snippets are matched verbatim: rewording a MUST
# fails loudly until its entry moves with it. "Never"/"always" without the
# token are style, not obligations: the MUST token is what triggers this check.

SKILLS = SRC / "skills"

DEFINITIONAL = "must here is a must-do"


MUST_PAIRINGS = {
    ('alloy-authoring', 'An assert MUST NOT restate a fact'): ("checked_by", "deixon_engine.gates.check_alloy"),
    ('alloy-authoring', 'Every model MUST have a witness'): ("checked_by", "deixon_engine.gates.check_alloy"),
    ('alloy-authoring', 'a violated check MUST be confirmed with `confirm_alloy_instance`'): ("checked_by", "deixon_engine.repro.FindingLog.report"),
    ('alloy-authoring', 'code enforces — and then the fact MUST carry'): ("checked_by", "deixon_engine.gates.check_alloy"),
    ('bot-team', 'Dev bots work headless and MUST NOT answer for the driver'): ("exempt", "agent/host behavior outside the engine's view (unsigned work is ignored, but the act itself is unobservable)"),
    ('bot-team', 'The dev bot MUST NOT write, edit, or re-sign `driver.json`'): ("exempt", 'filesystem writes outside tool calls are invisible to the engine'),
    ('bot-team', 'The private key MUST NOT enter the workspace'): ("exempt", "host-side hygiene outside the engine's view"),
    ('bot-team', 'You MUST NOT decide for the driver'): ("exempt", "agent/host behavior outside the engine's view (unsigned work is ignored, but the act itself is unobservable)"),
    ('change-guard', 'Golden accepts MUST come from the person'): ("checked_by", "deixon_engine.guard.jit.review",
                                                                                 "golden_review"),
    ('change-guard', 'You MUST NOT decide for them'): ("exempt", 'tool cannot tell who chose (prose No check)'),
    ('change-guard', 'You MUST NOT re-approve to clear a BLOCKING or WARN item yourself'): ("checked_by", "deixon_engine.guard.jit.approve", "golden_approve"),
    ('change-guard', 'You MUST NOT waive for them'): ("checked_by", "deixon_engine.workflow.waivers.record_recheck_waiver"),
    ('change-guard', 'You MUST drop a property only when the person names it'): ("checked_by", "deixon_engine.guard.jit.approve", "golden_approve"),
    ('change-guard', 'you MUST NOT file it'): ("checked_by", "deixon_engine.survey.contract_proposals.propose_contracts", "propose_contracts"),
    ('first-look', 'Every VARIABLE of every spec MUST be classified'): ("exempt", 'triage reports unclassified; confirmation refuses TODO-marked unclassified'),
    ('first-look', 'Every proposal ranked above your lowest choice MUST'): ("checked_by", "deixon_engine.survey.slices._refuse_unscreened"),
    ('first-look', 'Every verdict you quote MUST carry its bounds'): ("exempt", 'check_report_draft verifies a submitted draft; the call is agent discipline'),
    ('first-look', 'For every open question you MUST call `ask_deployment_question`'): ("exempt", 'unasked surfaces as unconfirmed; nothing fails'),
    ('first-look', 'You MUST NOT answer it yourself'): ("unexpressible", {'tool': 'ask_deployment_question', 'absent': ['answer']}),
    ('first-look', 'You MUST NOT write or'): ("exempt", 'the write is never refused; a late file is surfaced loudly and only the person re-freezes it'),
    ('first-look', 'You MUST name that'): ("exempt", 'check_report_draft verifies a submitted draft; the call is agent discipline'),
    ('first-look', 'You MUST quote the boundary line'): ("exempt", 'check_report_draft verifies a submitted draft; the call is agent discipline'),
    ('first-look', 'depth choices MUST be screened'): ("checked_by", "deixon_engine.survey.slices._refuse_unscreened"),
    ('first-look', 'the report MUST carry the coverage block last'): ("checked_by",
                                                                      "deixon_engine.review.prose.require_coverage_block"),
    ('first-look', 'the report MUST say that you did'): ("exempt", 'check_report_draft verifies a submitted draft; the call is agent discipline'),
    ('first-look', 'the screen MUST cover at least 5 of'): ("checked_by", "deixon_engine.survey.slices._refuse_unscreened"),
    ('model-slice', 'A client module MUST `INSTANCE`'): ("checked_by", "deixon_engine.compose.check.check_module_spec"),
    ('model-slice', 'Each property you report MUST have been shown falsifiable'): ("exempt", 'unrefuted is labeled, not refused'),
    ('model-slice', 'Every VARIABLE MUST be classified'): ("checked_by", "deixon_engine.skeleton.tla.require_classified"),
    ('model-slice', 'Every element you write or change MUST be marked'): ("checked_by", "deixon_engine.skeleton.regen.require_preserved"),
    ('model-slice', 'Every property definition MUST carry an English claim'): ("checked_by", "deixon_engine.skeleton.tla.require_claims"),
    ('model-slice', 'Every proposal ranked above your lowest choice MUST'): ("checked_by", "deixon_engine.survey.slices._refuse_unscreened"),
    ('model-slice', "Every thread's final `pc` label MUST be a terminal label"): ("exempt", 'unknown region yields uncertain, not refused'),
    ('model-slice', 'Its variables MUST be variables of the module spec'): ("checked_by", "deixon_engine.compose.interfaces.publish_interface"),
    ('model-slice', 'MUST be classified as exactly one of four'): ("checked_by", "deixon_engine.skeleton.tla.require_classified"),
    ('model-slice', 'MUST say "branch conditions checked only in part"'): ("exempt", 'check_report_draft verifies a submitted draft; the call is agent discipline'),
    ('model-slice', 'MUST say so in those words'): ("exempt", 'check_report_draft verifies a submitted draft; the call is agent discipline'),
    ('model-slice', 'The spec MUST model every function listed under `writers`'): ("checked_by", "deixon_engine.skeleton.tla.require_scope_covered"),
    ('model-slice', 'You MUST quote its verdict'): ("exempt", 'check_report_draft verifies a submitted draft; the call is agent discipline'),
    ('model-slice', 'You MUST re-read that code and update the element'): ("checked_by", "deixon_engine.skeleton.regen.require_no_pending_revisits"),
    ('model-slice', 'and you MUST say that you did'): ("exempt", 'check_report_draft verifies a submitted draft; the call is agent discipline'),
    ('model-slice', "every blocked thread's final `pc` label MUST name the action"): ("exempt", 'unknown region yields uncertain, not refused'),
    ('model-slice', 'you MUST give its reason'): ("exempt", 'check_report_draft verifies a submitted draft; the call is agent discipline'),
    ('refine-step-5b', 'Before editing anything, you MUST'): ("exempt", 'edits are agent actions; no pre-edit check'),
    ('refine-step-2', 'Every requirement MUST be carried'): ("checked_by", "deixon_engine.refine.compose.pin_feature"),
    ('refine-requirements', 'MUST NOT and never; each carries its check'): ("exempt", 'defines the wording convention; not an obligation'),
    ('refine-step-1', 'MUST NOT ask for more prose'): ("exempt", 'demanding-vs-drafting is unobservable agent judgment'),
    ('refine-step-7', 'MUST NOT keep the guard, drop it, or reword a requirement'): ("exempt", 'edit choices unobservable pre-edit'),
    ('refine-step-7', 'MUST put it to the person as'): ("exempt", 'which question to ask is agent judgment; detection is not asking'),
    ('refine-requirements', 'Obligations use MUST'): ("exempt", 'defines the wording convention; not an obligation'),
    ('refine-step-1', "The EGM doc stays EGM's: MUST NOT edit it"): ("exempt", 'edits outside tool calls are invisible to the engine'),
    ('refine-step-1', 'The SDD files stay theirs: MUST NOT edit them'): ("exempt", 'edits outside tool calls are invisible to the engine'),
    ('refine-step-3b', 'You MUST ask the person about each one through `ask_user`'): ("exempt", "a silent choice is invisible by the prose's own admission"),
    ('refine-step-6b', 'You MUST keep the `canary` from each brief to yourself'): ("exempt", 'no check can prove a context was fresh (prose)'),
    ('refine-requirements', 'You MUST keep the whole form'): ("checked_by", "deixon_engine.refine.questions.check_question_text"),
    ('refine-requirements', 'You MUST translate a finding'): ("exempt", 'check_report_draft scans syntax, not translation; quality is agent-judged'),
    ('refine-requirements', 'so you MUST build one in'): ("exempt", 'form design guidance; nothing validates forms'),
    ('refine-step-8', 'the final report MUST say `fresh readers: off`'): ("exempt", 'check_report_draft verifies a submitted draft; the call is agent discipline'),
    ('refine-step-5', 'you MUST NOT answer for them'): ("unexpressible", {'tool': 'ask_user', 'absent': ['answer']}),
    ('report-issue', 'filings MUST come from the person'): ("checked_by",
                                                             "deixon_engine.diagnostics.github.file_issue"),
    ('report-issue', 'The repro MUST live under the bundle and carry no'): ("checked_by",
                                                             "deixon_engine.diagnostics.verify.verify_repro"),
    ('report-issue', 'with their own word. You MUST NOT'): ("exempt", 'tool cannot tell who chose (prose No check)'),
    ('review-diff', 'Every client listed under `out_of_clone_clients` MUST be named'): ("exempt", 'check_review_report validates a submitted report; E3 submission is agent discipline'),
    ('review-diff', 'For each entry you MUST write one sentence in the person'): ("exempt", 'check_review_report validates a submitted report; E3 submission is agent discipline'),
    ('review-diff', 'You MUST NOT touch any other element'): ("checked_by", "deixon_engine.review.diff._review"),
    ('start', 'Every claim about the design MUST still trace to a checked spec'): ("exempt", 'no tool compares report prose to specs'),
    ('start', 'Every progress report MUST be readable by someone'): ("exempt", 'check_report_draft verifies a submitted draft; the call is agent discipline'),
    ('start', 'a property you report as verified MUST have passed its checker'): ("exempt", 'no tool compares report prose to specs'),
    ('start', 'you MUST be able to name the spec and the verdict when asked'): ("exempt", 'agent knowledge, unobservable'),
    ('workflow', 'Auxiliaries that exist only for checking MUST'): ("exempt", 'detected in confirm refusals as guidance; marking is agent action'),
    ('workflow', 'Every run MUST go through `begin_run`'): ("checked_by", "deixon_engine.refine.begin.require_run"),
    ('workflow', 'S5 MUST NOT be reported complete while `workflow_done`'): ("checked_by", "deixon_engine.workflow.resolution.workflow_done"),
    ('workflow', 'you MUST declare'): ("exempt", 'declaring is agent discipline; gate_change refuses only an intent not refined since its last wording edit'),
    ('workflow', 'you MUST run `refine_intent`'): ("checked_by", "deixon_engine.refine.intent.require_refined"),
    ('workflow', 'you MUST dispose every recovered'): ("checked_by", "deixon_engine.workflow.carry._e0_gate", "carry_gate"),
    ('workflow', 'You MUST run `gate_change` on the change before completing an E2 flow'): ("checked_by", "deixon_engine.workflow.resolution.workflow_done"),
}


def _units(stem, skills_dir=None):
    """(unit_text, must_count) per list item or paragraph outside fences."""
    import re
    lines = (Path(skills_dir or SKILLS) / f"{stem}.md").read_text().splitlines()
    units, cur, in_fence = [], [], False
    def flush():
        if cur:
            units.append("\n".join(cur))
            cur.clear()
    for ln in lines:
        if ln.strip().startswith("```"):
            in_fence = not in_fence
        if not ln.strip() or (not in_fence and re.match(r"\s*(?:[-*]|\d+[.)])\s", ln)):
            flush()
        if ln.strip() and not in_fence:
            cur.append(ln)
    flush()
    return [(u, len(re.findall(r"\bMUST\b", u))) for u in units]


def _norm(text):
    import re
    return re.sub(r"\s+", " ", text).strip()


def _must_pairing_problems(skills_dir, pairings) -> list[str]:
    import re
    skills = sorted(p.stem for p in Path(skills_dir).glob("*.md"))
    problems = []
    if not skills:
        problems.append("no skills found")
    for stem in skills:
        text = (Path(skills_dir) / f"{stem}.md").read_text()
        norm = _norm(re.sub(r"```.*?```", "", text, flags=re.S))
        entries = {s: v for (sk, s), v in pairings.items() if sk == stem}
        for snippet in entries:
            if norm.count(snippet) != 1:
                problems.append(f"{stem}: snippet matches {norm.count(snippet)}x: {snippet[:60]!r}")
        for unit, n_must in _units(stem, skills_dir):
            if not n_must or DEFINITIONAL in _norm(unit).lower():
                continue
            unorm = _norm(unit)
            hits = [s for s in entries if s in unorm]
            if len(hits) != n_must:
                problems.append(f"{stem}: {n_must} MUST(s) but {len(hits)} entries match in: {unorm[:90]!r}")
                continue
            for s in hits:
                want_checked = entries[s][0] in ("checked_by", "unexpressible")
                marked_checked = re.search(r"\*\*checked\*\*", unit, re.I) is not None
                marked_no = re.search(r"\*\*no check", unit, re.I) is not None
                ok = marked_checked if want_checked else marked_no
                if not ok:
                    problems.append(f"{stem}: no {'checked' if want_checked else 'no-check'} marker for {s[:60]!r}")
    return problems


def test_every_skill_must_is_paired_or_exempt():
    problems = _must_pairing_problems(SKILLS, MUST_PAIRINGS)
    assert problems == [], problems[0]


#: Every MUST-bearing skill unit the pairing mapper covers. Pinned so a unit the mapper stops seeing is a count
#: mismatch even when all the units it still sees are correctly paired.
SKILL_MUST_UNIT_COUNT = 66


def _mapper_covers_every_unit(skills_dir, pairings) -> list[str]:
    problems = _must_pairing_problems(skills_dir, pairings)
    counted = 0
    for stem in sorted(p.stem for p in Path(skills_dir).glob("*.md")):
        entries = {s: v for (sk, s), v in pairings.items() if sk == stem}
        for unit, n_must in _units(stem, skills_dir):
            if not n_must or DEFINITIONAL in _norm(unit).lower():
                continue
            counted += 1
            if not any(s in _norm(unit) for s in entries):
                problems.append(f"{stem}: unit left out of the mapper: {_norm(unit)[:90]!r}")
    if counted != SKILL_MUST_UNIT_COUNT:
        problems.append(f"the mapper counted {counted} MUST units, pinned {SKILL_MUST_UNIT_COUNT}")
    return problems


def test_every_skill_unit_is_counted_and_mapped():
    problems = _mapper_covers_every_unit(SKILLS, MUST_PAIRINGS)
    assert problems == [], problems[0]


def _resolve(dotted):
    import importlib
    parts = dotted.split(".")
    for i in range(len(parts), 0, -1):
        try:
            obj = importlib.import_module(".".join(parts[:i]))
            break
        except ImportError:
            continue
    else:
        raise AssertionError(f"unresolvable: {dotted}")
    for attr in parts[i:]:
        obj = getattr(obj, attr)
    return obj


def _raises(func, names):
    """Whether calling ``func`` can raise one of ``names``. A raise counts only on a
    reachable path: nothing terminal (return/raise/break/continue) precedes it in its
    block, no constant-false condition guards it, and it is not inside a nested
    definition (its own flow). Conservative toward reachable otherwise (loop bodies
    count): this trips visible dead raises, not full control-flow analysis."""
    import ast, inspect, textwrap
    tree = ast.parse(textwrap.dedent(inspect.getsource(func)))
    func_node = next(n for n in ast.walk(tree)
                     if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))

    def _named(node):
        call = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
        name = call.id if isinstance(call, ast.Name) else getattr(call, "attr", "")
        return name in names

    def _const(test):
        try:
            return bool(ast.literal_eval(test))
        except Exception:
            return None                       # unknown: both branches live

    def _scan(stmts):
        for stmt in stmts:
            if isinstance(stmt, ast.Raise):
                if stmt.exc is not None and _named(stmt):
                    return True
            elif isinstance(stmt, ast.If):
                c = _const(stmt.test)
                if c is not False and _scan(stmt.body):
                    return True
                if c is not True and _scan(stmt.orelse):
                    return True
            elif isinstance(stmt, ast.While):
                if _const(stmt.test) is not False and _scan(stmt.body):
                    return True
                if _scan(stmt.orelse):
                    return True
            elif isinstance(stmt, ast.For):
                if _scan(stmt.body) or _scan(stmt.orelse):
                    return True
            elif isinstance(stmt, ast.With):
                if _scan(stmt.body):
                    return True
            elif isinstance(stmt, ast.Try):
                if _scan(stmt.body):
                    return True
                for handler in stmt.handlers:
                    if _scan(handler.body):
                        return True
                if _scan(stmt.orelse) or _scan(stmt.finalbody):
                    return True
            elif isinstance(stmt, ast.Match):
                for case in stmt.cases:
                    if _scan(case.body):
                        return True
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue                      # nested scope: its own flow
            if isinstance(stmt, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                return False                  # the rest of this block is dead
        return False

    return _scan(func_node.body)


def _raises_live(x):
    if x:
        raise ValueError("live")


def _raises_dead_after_return(x):
    return x
    raise ValueError("dead")                  # noqa: B018 - deliberate dead raise


def _raises_dead_under_false(x):
    if False:
        raise ValueError("dead")
    return x


def _raises_nested(x):
    def inner():
        raise ValueError("another flow")
    return x


def test_raises_counts_only_reachable_paths():
    assert _raises(_raises_live, {"ValueError"}) is True
    assert _raises(_raises_dead_after_return, {"ValueError"}) is False
    assert _raises(_raises_dead_under_false, {"ValueError"}) is False
    assert _raises(_raises_nested, {"ValueError"}) is False


def _refused_alongside(funcname):
    import ast
    for path in TESTS.rglob("test_*.py"):
        try:
            tree = ast.parse(path.read_text(errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                seg = ast.get_source_segment(path.read_text(errors="replace"), node) or ""
                if funcname in seg and '"refused"' in seg:
                    return True
    return False


def test_every_pairing_points_at_real_enforcement():
    import ast
    server_src = (SRC / "mcp" / "server.py").read_text()
    server_tree = ast.parse(server_src)
    tested = set().union(*(names_tested_under_raises(p.read_text(errors="replace"))
                           for p in TESTS.rglob("test_*.py")))
    for (stem, snippet), entry in sorted(MUST_PAIRINGS.items()):
        kind, payload = entry[0], entry[1]
        via = entry[2] if len(entry) > 2 else None
        if kind == "exempt":
            assert payload.strip(), f"{stem}: empty exemption for {snippet[:50]!r}"
            continue
        if kind == "unexpressible":
            found = [n for n in ast.walk(server_tree)
                     if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == payload["tool"]]
            assert found, f"{stem}: tool {payload['tool']} not in mcp/server.py"
            params = {a.arg.lower() for a in found[0].args.posonlyargs + found[0].args.args
                      + found[0].args.kwonlyargs}
            missing = [a for a in payload["absent"] if a.lower() in params]
            assert not missing, f"{stem}: {payload['tool']} grew {missing}"
            continue
        func = _resolve(payload)
        if _raises(func, REFUSALS):
            assert func.__name__ in tested, f"{stem}: {payload} has no negative test"
        elif via is not None and _raises(func, {"ValueError"}) and (
                via in tested or _refused_alongside(via)):
            pass      # ValueError through a tested caller that surfaces refusal
        else:
            raise AssertionError(f"{stem}: {payload} neither raises a refusal nor a tested path")


# ---------------------------------------------------------------- rule 12: mutation rows and replay

MUTATIONS = {
    "must-sentence-added-with-no-pairing": {
        "rel": "skills/start.md",
        "old": ("- Never ask the person to read TLA+ or Alloy. Never paste spec syntax into a question,\n"
                "  a report, or chat. The tools refuse it in forms; you refuse it everywhere else.\n"),
        "new": ("- Never ask the person to read TLA+ or Alloy. Never paste spec syntax into a question,\n"
                "  a report, or chat. The tools refuse it in forms; you refuse it everywhere else.\n"
                "  You MUST read the skill before acting.\n"),
        "test": "test_every_skill_must_is_paired_or_exempt",
        "probe": "_must_pairing_problems",
    },
    "must-pairing-table-hand-edited": {
        "rel": "tests/test_rules.py",
        "old": "    ('workflow', 'S5 MUST NOT be reported complete while `workflow_done`'): (\"checked_by\", \"deixon_engine.workflow.resolution.workflow_done\"),\n",
        "new": "",
        "test": "test_every_skill_must_is_paired_or_exempt",
        "probe": "test_every_skill_must_is_paired_or_exempt",
    },
    "skill-unit-left-out-of-the-mapper": {
        "rel": "tests/test_rules.py",
        "old": "    return [(u, len(re.findall(r\"\\bMUST\\b\", u))) for u in units]\n",
        "new": "    return [(u, len(re.findall(r\"\\bMUST\\b\", u))) for u in units][:-1]   # mutation: one unit per skill left out of the mapper\n",
        "test": "test_every_skill_unit_is_counted_and_mapped",
        "probe": "test_every_skill_unit_is_counted_and_mapped",
    },
}


HERE = Path(__file__).resolve()


def _mutant_rule_module(needle, replacement):
    source = HERE.read_text()
    assert source.count(needle) == 1, f"the mutation's line is gone or ambiguous: {needle!r}"
    module = types.ModuleType("rules_mutant")
    module.__file__ = str(HERE)
    exec(compile(source.replace(needle, replacement, 1), module.__file__, "exec"), module.__dict__)
    return module


def _assert_must_pairing_holds(skills_dir):
    problems = _must_pairing_problems(skills_dir, MUST_PAIRINGS)
    assert problems == [], problems[0]


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {
        "must-sentence-added-with-no-pairing",
        "must-pairing-table-hand-edited",
        "skill-unit-left-out-of-the-mapper",
    }
    assert len(MUTATIONS) == 3
    for name, row in MUTATIONS.items():
        path = ROOT / row["rel"] if row["rel"].startswith("tests/") else SRC / row["rel"]
        text = path.read_text()
        assert text.count(row["old"]) == 1, f"{name}: anchor matches {text.count(row['old'])} times"
        assert row["new"] != row["old"], name
        assert callable(globals().get(row["test"])), (name, row["test"])
        assert callable(globals().get(row["probe"])), (name, row["probe"])


def test_mutation_row_bites(tmp_path):
    for name, row in MUTATIONS.items():
        if row["rel"].startswith("tests/"):
            globals()[row["test"]]()
            mutant = _mutant_rule_module(row["old"], row["new"])
            with pytest.raises(AssertionError):
                getattr(mutant, row["test"])()
            continue
        _assert_must_pairing_holds(SKILLS)
        dst = tmp_path / name / "skills"
        shutil.copytree(SKILLS, dst)
        target = dst / Path(row["rel"]).name
        text = target.read_text()
        assert text.count(row["old"]) == 1
        target.write_text(text.replace(row["old"], row["new"], 1))
        with pytest.raises(AssertionError):
            _assert_must_pairing_holds(dst)
