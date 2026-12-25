"""The skill lint sorts every must-do sentence by what checks it.

The lint is a development tool over deixon's own
skills; it never runs on a target project.
"""

import importlib
import importlib.util
import itertools
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "dev"))

import skill_lint as L  # noqa: E402

TOOLS = frozenset({"refine_done", "ask_user", "analyse_behaviour", "choose_slices"})
KINDS = frozenset({"unknown-input", "unstated-guard", "allowed"})


def cats(text):
    return [(h.category, h.text) for h in L.lint_text(text, tools=TOOLS, kinds=KINDS)]


def one(text):
    got = cats(text)
    assert len(got) == 1, got
    return got[0][0]


def test_a_marker_counts_only_for_its_own_sentence():
    text = ("7. **Outside inputs.** While you write the spec, tag every step that depends on an outside outcome. "
            "One input carries the same name on each step (**checked**: the lint).\n")
    assert cats(text) == [("unmarked-unprompted",
                           "While you write the spec, tag every step that depends on an outside outcome.")]


def test_each_category():
    assert one("- Ask it through `ask_user` unchanged (**checked**).\n") == "checked"
    assert one("- You MUST keep the canary to yourself (**no check**).\n") == "no-check"
    assert one("- You MUST tag an input; until then `refine_done` refuses with `inputs-undeclared`.\n") == "refusal"
    assert one("- Ask each finding through `ask_user`.\n") == "unmarked-prompted"
    assert one("- Never record an acceptance the person did not give.\n") == "unmarked-unprompted"


def test_a_finding_kind_or_the_steps_lead_in_is_a_prompt():
    assert one("- For `unstated-guard`, you MUST ask the person.\n") == "unmarked-prompted"
    assert one("- **When `analyse_behaviour` reports a guard:** you MUST ask the person.\n") == "unmarked-prompted"


def test_a_refusal_needs_a_tool_or_a_reason_named():
    assert one("- You MUST tag it, or the tool refuses.\n") == "unmarked-unprompted"
    assert one("- You MUST tag it, or `choose_slices` refuses.\n") == "refusal"


def test_descriptions_and_fenced_blocks_are_not_obligations():
    assert cats("The pool holds connections. It opens them on demand.\n") == []
    assert cats("```\nYou MUST NOT see this.\n```\n") == []
    assert cats("| You MUST | not a sentence |\n") == []


def test_obligation_words_inside_code_spans_do_not_count():
    assert cats("- The tag is `never-applies` here.\n") == []


def test_listed_verbs_after_a_bold_lead_in_and_after_a_leading_clause():
    assert one("1. **Number them.** Record each one in the document.\n") == "unmarked-unprompted"
    assert one("- When in doubt, tag: one question too many beats a missed one.\n") == "unmarked-unprompted"
    assert cats("- When in doubt, the tool decides.\n") == []


def test_line_numbers_point_at_the_sentence():
    text = "# Title\n\n1. **Step.** The tools do this.\n   Then, you MUST ask.\n"
    (hit,) = L.lint_text(text, tools=TOOLS, kinds=KINDS)
    assert hit.line == 4


def test_the_inputs_v1_sentence_is_reported_unmarked_and_unprompted():
    # The smoke case: the shape of a paragraph agents read and skipped.
    text = ("   **Outside inputs.** While you write the TLA+ spec, tag every step that depends on an\n"
            "   outcome from outside the system: `\\* @input <name>: <what>`. That means a database.\n"
            "   When in doubt, tag: one question too many beats a missed one. One input that\n"
            "   guards several steps carries the same name and words on each (**checked**: the lint).\n")
    got = cats(text)
    assert got[0][0] == "unmarked-unprompted" and got[0][1].startswith("While you write the TLA+ spec, tag")


def test_main_refuses_without_a_path(capsys):
    assert L.main([]) == 2
    assert "Usage" in capsys.readouterr().out


def test_main_is_advisory_and_prints_counts(tmp_path, capsys):
    f = tmp_path / "s.md"
    f.write_text("- Never do this.\n")
    assert L.main([str(f)]) == 0
    out = capsys.readouterr().out
    assert "unmarked-unprompted" in out and "counts:" in out


SKILLS = ROOT / "src" / "deixon_engine" / "skills"

#: Ratchet baseline: unmarked counts per skill file, (prompted, unprompted), as
#: `lint_paths` reports them. A file may only go down: lower the entry in the same
#: commit that marks obligations. Never raise an entry; a new file needs its own row.
RATCHET_BASELINE = {
    "alloy-authoring.md": (0, 10),
    "bot-team.md": (0, 8),
    "change-guard.md": (0, 18),
    "first-look.md": (2, 53),
    "issue-triage.md": (0, 0),
    "judge-setup.md": (0, 8),
    "model-slice.md": (1, 63),
    "model-slice-go.md": (0, 7),
    "model-slice-java.md": (0, 6),
    "model-slice-node.md": (0, 4),
    "model-slice-python.md": (0, 19),
    "refine-requirements.md": (0, 0),
    "refine-step-0.md": (0, 0),
    "refine-step-1.md": (0, 0),
    "refine-step-10.md": (0, 0),
    "refine-step-11.md": (0, 0),
    "refine-step-1b.md": (0, 0),
    "refine-step-2.md": (0, 0),
    "refine-step-3.md": (0, 0),
    "refine-step-3b.md": (0, 0),
    "refine-step-4.md": (0, 0),
    "refine-step-5.md": (0, 0),
    "refine-step-5b.md": (0, 0),
    "refine-step-6.md": (0, 0),
    "refine-step-6b.md": (0, 0),
    "refine-step-7.md": (0, 0),
    "refine-step-7b.md": (0, 0),
    "refine-step-8.md": (0, 0),
    "refine-step-8b.md": (0, 0),
    "refine-step-9.md": (0, 0),
    "report-issue.md": (0, 6),
    "review-diff.md": (1, 18),
    "start.md": (1, 14),
    "verify-fix.md": (0, 0),
    "workflow.md": (0, 0),
}


def test_unmarked_counts_never_grow():
    assert sorted(RATCHET_BASELINE) == sorted(p.name for p in SKILLS.glob("*.md"))
    current: dict[str, list[int]] = {}
    for h in L.lint_paths([SKILLS]):
        counts = current.setdefault(Path(h.path).name, [0, 0])
        if h.category == "unmarked-prompted":
            counts[0] += 1
        elif h.category == "unmarked-unprompted":
            counts[1] += 1
    for name, allowed in RATCHET_BASELINE.items():
        got = current.get(name, (0, 0))
        assert got[0] <= allowed[0] and got[1] <= allowed[1], \
            f"{name}: unmarked {tuple(got)} exceeds baseline {allowed} — mark it or fix the lint"


#: Stickiness S1: marked-`no check` counts per skill file. The unmarked ratchet above cannot see
#: prose that marks itself unchecked, so this one never grows either: convert a `no check` to a
#: `checked` one, never add. A new file needs its own row.
NOCHECK_BASELINE = {
    "alloy-authoring.md": 0,
    "bot-team.md": 0,
    "change-guard.md": 0,
    "first-look.md": 6,
    "issue-triage.md": 1,
    "judge-setup.md": 1,
    "model-slice.md": 6,
    "model-slice-go.md": 0,
    "model-slice-java.md": 0,
    "model-slice-node.md": 0,
    "model-slice-python.md": 0,
    "refine-requirements.md": 13,
    "refine-step-0.md": 2,
    "refine-step-1.md": 11,
    "refine-step-10.md": 2,
    "refine-step-11.md": 1,
    "refine-step-1b.md": 3,
    "refine-step-2.md": 1,
    "refine-step-3.md": 0,
    "refine-step-3b.md": 1,
    "refine-step-4.md": 0,
    "refine-step-5.md": 2,
    "refine-step-5b.md": 1,
    "refine-step-6.md": 1,
    "refine-step-6b.md": 7,
    "refine-step-7.md": 4,
    "refine-step-7b.md": 7,
    "refine-step-8.md": 2,
    "refine-step-8b.md": 1,
    "refine-step-9.md": 1,
    "report-issue.md": 0,
    "review-diff.md": 2,
    "start.md": 3,
    "verify-fix.md": 0,
    "workflow.md": 2,
}


def _nocheck_problems(skills_dir, baseline) -> list[str]:
    problems = []
    if sorted(p.name for p in Path(skills_dir).glob("*.md")) != sorted(baseline):
        return [f"shipped skills != baseline rows: {sorted(baseline)}"]
    current: dict[str, int] = {}
    for h in L.lint_paths([Path(skills_dir)]):
        if h.category == "no-check":
            current[Path(h.path).name] = current.get(Path(h.path).name, 0) + 1
    for name, allowed in baseline.items():
        if current.get(name, 0) > allowed:
            problems.append(f"{name}: no-check {current.get(name, 0)} exceeds baseline {allowed}")
    return problems


def test_marked_no_check_counts_never_grow():
    assert _nocheck_problems(SKILLS, NOCHECK_BASELINE) == []


def test_the_no_check_ratchet_bites(tmp_path):
    """Rule 12's replay for the S1 ratchet: one added marked-unchecked sentence fails the probe."""
    import shutil
    copied = tmp_path / "skills"
    shutil.copytree(SKILLS, copied)
    target = copied / "workflow.md"
    target.write_text(target.read_text(encoding="utf-8")
                      + "\nYou MUST file the report by hand (**No check**: agent action).\n",
                      encoding="utf-8")
    assert _nocheck_problems(SKILLS, NOCHECK_BASELINE) == []
    problems = _nocheck_problems(copied, NOCHECK_BASELINE)
    assert problems == ["workflow.md: no-check 3 exceeds baseline 2"]


#: One home per piece of input knowledge (the policy's Q5): each diagnostic shape's name, each
#: shape's remedy wording and the run's static-only rule live in one place, and every other site
#: points at it. A second copy is how a skill and a `hint` drift apart.
SHAPES = ("effect-timing", "unlocated-step", "derived-state")
#: The remedy each shape's `hint` carries inside `confirm.py`.
REMEDIES = ("split the step at the call", "give its action an @at tag", "mark it @ghost")
STATIC_ONLY_HOME = "first-look.md"
CONFIRM = ROOT / "src" / "deixon_engine" / "confirm.py"


def _skills() -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in SKILLS.glob("*.md")}


def _tool_prose(path: Path) -> str:
    """The module's prose with the breaks of an implicit string concatenation joined: a `hint` is
    one sentence, written across as many source lines as it likes."""
    return re.sub(r'"\s*\n\s*"', "", path.read_text(encoding="utf-8"))


def test_each_diagnostic_shape_has_one_skill_home():
    texts = _skills()
    for shape in SHAPES:
        homes = [n for n, t in texts.items() if shape in t]
        assert homes == ["model-slice.md"], (shape, homes)
        assert texts["model-slice.md"].count(shape) == 1, shape     # one pointer bullet, not two
    section = texts["model-slice.md"].split("## 5. Counterexamples and static confirmation", 1)[1]
    section = section.split("\n## ", 1)[0]
    pointers = [ln for ln in section.splitlines() if ln.strip().startswith("- A `diagnostics` entry")]
    assert len(pointers) == len(SHAPES), pointers
    for shape, line in zip(SHAPES, pointers):
        assert f'"shape": "{shape}"' in line, (shape, line)
        assert "`hint`" in line, (shape, line)      # the pointer sends the agent to the tool's words


def test_a_diagnostic_remedy_lives_in_the_tool_not_in_a_skill():
    prose = _tool_prose(CONFIRM)
    texts = _skills()
    for phrase in REMEDIES:
        assert phrase in prose, phrase
        copied = [n for n, t in texts.items() if phrase in t]
        assert copied == [], (phrase, copied)


def test_the_retired_harness_section_is_gone_and_its_refusal_has_one_home():
    texts = _skills()
    for name, text in texts.items():
        assert "Loop and callback harnesses" not in text, name
    homes = [n for n, t in texts.items() if "reproduce_counterexample" in t]
    assert homes == ["model-slice.md"], homes


def test_the_static_only_rule_has_one_skill_home():
    texts = _skills()
    for marker in ("never runs the code to reach a verdict", "recorded-call replay"):
        homes = [n for n, t in texts.items() if marker in t]
        assert homes == [STATIC_ONLY_HOME], (marker, homes)
    assert f"`{STATIC_ONLY_HOME}` step 0" in texts["model-slice.md"]


#: Backticked call-forms (``name(``) in skill prose that are not MCP tools, with why
#: each is allowed. Anything cited this way that is neither a tool nor listed here fails
#: the test below: a renamed or removed tool leaves exactly such a stale citation.
NON_TOOL_CALLS = frozenset({
    # builtins
    "len", "list", "open", "range",
    # example/prose identifiers (Go stdlib, Java walkthrough, hypothetical APIs, patches)
    "Add", "Len", "Pub", "Reject", "WorkerCrash", "_release_acquired", "connect", "is_alive",
    "lock", "loop_forever", "loop_start", "prepare", "stop", "unlock",
    # directory/prose plurals (example(s)/, doc(s)/, demo(s)/, sample(s)/, benchmark(s)/)
    "benchmark", "demo", "doc", "example", "sample",
    # prose about caller code, not tool calls
    "pause_reading", "resume_reading",
    # placeholder
    "TODO",
})


def _call_forms(text: str):
    """(line number, name) for backticked ``name(`` outside fenced blocks (tables included)."""
    import re
    out = []
    fenced = False
    for no, line in enumerate(text.splitlines(), 1):
        if re.match(r"\s*(```|~~~)", line):
            fenced = not fenced
            continue
        if fenced:
            continue
        for m in re.finditer(r"`([A-Za-z_][A-Za-z_0-9]*)\(", line):
            out.append((no, m.group(1)))
    return out


def _cited_call_forms_reference_real_tools(server_module):
    """Every backticked call-form in the skills names a tool the server builds or a classified non-tool."""
    tools = frozenset(server_module.build_server(prerequisite_problems=[])._tool_manager._tools)
    for f in sorted(SKILLS.glob("*.md")):
        for no, name in _call_forms(f.read_text()):
            assert name in tools or name in NON_TOOL_CALLS, \
                f"{f.name}:{no}: `{name}(` names no tool — fix the citation or classify it in NON_TOOL_CALLS"


def test_every_cited_tool_call_names_a_real_tool():
    from deixon_engine.mcp import server as server_module
    _cited_call_forms_reference_real_tools(server_module)


def _fenced_blocks(text: str, tag: str):
    """Contents of fenced blocks tagged exactly ``tag``."""
    import re
    out, current = [], None
    for line in text.splitlines():
        m = re.match(r"\s*```(\w*)\s*$", line)
        if m:
            if current is None and m.group(1) == tag:
                current = []
            elif current is not None:
                out.append("\n".join(current))
                current = None
            continue
        if current is not None:
            current.append(line)
    return out


def _tla_parse_errors(block: str, tmp_path, tag: str):
    """SANY errors for one ```tla example, or () when it is well-formed.

    Examples are sketches: the wrapper supplies the standard library and declares
    free identifiers (thread ids like Notifier) as constants, so only genuinely
    broken TLA+ fails. Anything SANY reports beyond unknown identifiers fails.
    """
    import re
    from deixon_engine.checker.tlc import run_sany
    guess: set[str] = set()
    errors: tuple = ()
    for _ in range(3):
        consts = f"CONSTANTS {', '.join(sorted(guess))}\n" if guess else ""
        p = tmp_path / f"{tag}.tla"  # SANY needs filename == module
        p.write_text(f"---- MODULE {tag} ----\nEXTENDS Naturals, Integers, Sequences, FiniteSets, TLC\n"
                     f"{consts}{block}\n====\n")
        errors = run_sany(p).errors
        unknown = {m.group(1) for e in errors for m in [re.search(r"Unknown operator: `([^']+)'", e)]
                   if m and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", m.group(1))}
        if not unknown or unknown <= guess:
            return errors
        guess |= unknown
    return errors


def test_fenced_spec_examples_parse(tmp_path):
    from deixon_engine.checker.alloy import run_alloy_text
    seen = []
    for f in sorted(SKILLS.glob("*.md")):
        text = f.read_text()
        for i, block in enumerate(_fenced_blocks(text, "tla")):
            errors = _tla_parse_errors(block, tmp_path, f"SkillEx{i}")
            assert not errors, f"{f.name}: ```tla block {i} does not parse: {errors}"
            seen.append((f.name, i, "tla"))
        for i, block in enumerate(_fenced_blocks(text, "alloy")):
            run_alloy_text(block)  # raises SpecError unless it parses and typechecks
            seen.append((f.name, i, "alloy"))
    assert seen, "no fenced spec examples found — the test is vacuous"


REFINE = ROOT / "src" / "deixon_engine" / "skills" / "refine-requirements.md"


def test_refine_requirements_has_no_unmarked_obligations():
    unmarked = [h for h in L.lint_text(REFINE.read_text(), str(REFINE)) if h.category in L.UNMARKED]
    assert unmarked == []


def test_refine_requirements_fits_the_judgement_length_bound():
    lines = REFINE.read_text().splitlines()
    assert len(lines) <= 250, len(lines)


def test_refine_requirements_carries_the_standard_header():
    text = REFINE.read_text()
    for field in ("**Use when:**", "**Freedom:**", "**Load:**", "**Tools:**", "**Checked by:**"):
        assert field in text, field


def test_refine_step_1_carries_the_sdd_branch():
    text = " ".join((SKILLS / "refine-step-1.md").read_text().split())
    assert "**From SDD (upstream, only when the person chose it).**" in text
    assert "Call `read_sdd_source`" in text
    assert "never number proposals or constraints" in text
    assert "the map in `renumbered`" in text
    assert "Put `Source: SDD <dir/file>` above the requirements" in text
    assert "The SDD files stay theirs: MUST NOT edit them" in text


def test_refine_step_1_routes_sdd_signals():
    text = " ".join((SKILLS / "refine-step-1.md").read_text().split())
    assert "Route the returned signals instead of numbering them" in text
    assert "model each scenario as a `@req`-tagged action for scenario acceptance" in text
    assert "carry each `nfr` line into the NFR pass" in text

# ---------------------------------------------------------------- the replay rows

#: Rule 12's replay row: renaming a tool in the server only leaves every skill that cites the old name
#: pointing at a tool the server no longer registers. The anchor occurs exactly once in the shipped module.
MUTATIONS = {
    "tool-renamed-in-the-server-only": {
        "module": "deixon_engine.mcp.server",
        "old": '    def lazy_check(base_root: str, head_root: str, budget: StrictInt = 3, '
               'proposal: str | None = None) -> dict:\n',
        "new": '    def lazy_check_v2(base_root: str, head_root: str, budget: StrictInt = 3, '
               'proposal: str | None = None) -> dict:\n',
        "test": "test_every_cited_tool_call_names_a_real_tool",
        "probe": _cited_call_forms_reference_real_tools,
    },
}

_SERIAL = itertools.count()


def _mutant_module(qualname: str, needle: str, replacement: str, workspace: Path):
    """``qualname``'s module with one textual patch, loaded under a unique in-package name."""
    source = Path(importlib.import_module(qualname).__file__).read_text(encoding="utf-8")
    assert source.count(needle) == 1, f"the row patches {qualname} {source.count(needle)} times, not once"
    package, _, leaf = qualname.rpartition(".")
    unique = f"{package}._mutant_{leaf}_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source.replace(needle, replacement, 1), encoding="utf-8")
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


def test_every_mutation_row_bites(tmp_path):
    """The probe passes on the shipped server and fails on the patched copy, at the citation it names."""
    assert set(MUTATIONS) == {"tool-renamed-in-the-server-only"}
    from deixon_engine.mcp import server as shipped
    for name, row in sorted(MUTATIONS.items()):
        assert row["test"] in globals(), f"{name} names no test in this file: {row['test']}"
        row["probe"](shipped)
        mutant = _mutant_module(row["module"], row["old"], row["new"], tmp_path / name)
        try:
            with pytest.raises(AssertionError):
                row["probe"](mutant)
        finally:
            sys.modules.pop(mutant.__name__, None)
