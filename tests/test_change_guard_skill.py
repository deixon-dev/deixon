"""change-guard.md: the agent's instructions for the golden tools name only tools and
parameters the server has, keep the person's decisions theirs, and say there is no hosted CI."""

import inspect
import re
from pathlib import Path

import pytest

from deixon_engine.mcp.server import build_server

SKILLS = Path(__file__).resolve().parent.parent / "src" / "deixon_engine" / "skills"


def _flat_in(skills: Path, name: str) -> str:
    return " ".join((skills / name).read_text().split())


def _flat(name: str) -> str:
    return _flat_in(SKILLS, name)


def _tools():
    return build_server(prerequisite_problems=[])._tool_manager._tools


def test_every_golden_call_and_parameter_the_skill_names_exists():
    text = _flat("change-guard.md")
    tools = _tools()
    calls = re.findall(r"`(golden_\w+)\(([^)]*)\)`", text)
    assert {name for name, _ in calls} == {"golden_review", "golden_approve", "golden_run"}
    for name, args in calls:
        params = set(inspect.signature(tools[name].fn).parameters)
        named = {a.strip() for a in args.split(",") if a.strip() not in ("", "...")}
        assert named <= params, (name, named - params)
    for word in set(re.findall(r"`(\w+)`", text)) & {"decision", "gate", "drop_properties",
                                                      "drop_alloy_properties", "ref", "base", "head"}:
        assert any(word in inspect.signature(t.fn).parameters for t in tools.values()), word
    for name in set(re.findall(r"`(golden_\w+)`", text)):
        assert name in tools, name


def test_the_skill_keeps_the_persons_decisions_theirs():
    t = _flat("change-guard.md")
    assert "You MUST NOT decide for them" in t
    assert "You MUST NOT re-approve to clear a BLOCKING or WARN item yourself" in t
    assert "You MUST drop a property only when the person names it" in t
    assert t.count("**No check") == 1                       # the unmechanised MUST says so (Rule 1); the drop and the re-approve are checked
    assert "(**checked**: the drop needs an elicitation accept record)" in t
    assert "an approval over a property that newly fails versus the store is refused" in t


def test_the_skill_says_there_is_no_ci_job_and_what_blocking_means():
    t = _flat("change-guard.md")
    assert "There is no hosted CI and no merge gate." in t
    assert ".git/deixon-guard/latest.txt" in t and "never blocks" in t
    assert "a BLOCKING item is a finding to reproduce, not yet a proven bug" in t
    assert '"no temporal or structural change in modelled slices" is a result' in t


def test_review_diff_points_to_the_change_guard_skill():
    assert "change-guard.md`, beside this file" in _flat("review-diff.md")

# ---------------------------------------------------------------- the replay row

BUDGET_SENTENCE = re.compile(r"--budget`, (\d+) s by default")


def _probe_skill_budget_matches_the_engine(skills: Path) -> None:
    """The prompt's stated default budget is the number the engine actually ships."""
    from deixon_engine.guard import hook
    text = _flat_in(skills, "change-guard.md")
    m = BUDGET_SENTENCE.search(text)
    assert m, "change-guard.md no longer states the guard's default budget"
    stated = int(m.group(1))
    assert stated == hook.DEFAULT_BUDGET, (
        f"the prompt says the guard's budget default is {stated}s but the engine's is {hook.DEFAULT_BUDGET}s")


def test_the_prompt_states_the_guard_budget_default_the_engine_ships():
    _probe_skill_budget_matches_the_engine(SKILLS)


MUTATIONS = {
    "prompt-sentence-contradicts-the-engine": {
        "file": "src/deixon_engine/skills/change-guard.md",
        "old": "1800 s by default",
        "new": "900 s by default",
        "test": "test_the_prompt_states_the_guard_budget_default_the_engine_ships",
        "probe": _probe_skill_budget_matches_the_engine,
    },
}


def test_every_mutation_row_bites(tmp_path):
    """The prompt sentence matches the engine on the shipped text and disagrees under the row's patch."""
    assert set(MUTATIONS) == {"prompt-sentence-contradicts-the-engine"}
    root = Path(__file__).resolve().parent.parent
    for name, row in sorted(MUTATIONS.items()):
        assert row["test"] in globals(), f"{name} names no test in this file: {row['test']}"
        row["probe"](SKILLS)
        source = (root / row["file"]).read_text(encoding="utf-8")
        assert source.count(row["old"]) == 1, f"the row patches {row['file']} {source.count(row['old'])} times"
        mutant_skills = tmp_path / name / "skills"
        mutant_skills.mkdir(parents=True, exist_ok=True)
        (mutant_skills / "change-guard.md").write_text(source.replace(row["old"], row["new"], 1),
                                                       encoding="utf-8")
        with pytest.raises(AssertionError):
            row["probe"](mutant_skills)
