"""The MCP server serves the agent skills: instructions, a resource and a
prompt per skill, and the read_skill tool, all from the wheel's skills folder."""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import itertools
import json
import shutil
import sys
from pathlib import Path

import pytest
from mcp.client import Client

from deixon_engine.refine.begin import ROUTES, route_for
from deixon_engine.mcp.server import build_server
from deixon_engine.mcp.skills import INSTRUCTIONS, SKILLS_DIR, UnknownSkill, skill_names, skill_text

SHIPPED = sorted(p.stem for p in (Path(__file__).resolve().parents[1] / "src/deixon_engine/skills").glob("*.md"))


def _with_client(fn):
    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy") as c:
            return await fn(c)
    return asyncio.run(go())


def _served_skill_problems(names, shipped, skills_dir_name) -> list[str]:
    problems = []
    if names != shipped:
        problems.append(f"served skills {names} != shipped {shipped}")
    if len(shipped) < 9:
        problems.append(f"fewer than 9 skills shipped: {shipped}")
    if skills_dir_name != "skills":
        problems.append(f"skills dir is named {skills_dir_name!r}, not 'skills'")
    return problems


def test_every_shipped_skill_is_served_and_nothing_else():
    problems = _served_skill_problems(skill_names(), SHIPPED, SKILLS_DIR.name)
    assert problems == [], problems[0]


def test_the_server_sends_instructions_naming_the_first_skill_and_the_plain_words_rule():
    instr = _with_client(lambda c: _async(c.instructions))
    assert instr == INSTRUCTIONS
    assert "read_skill" in instr and "'start'" in instr and "never heard of formal specs" in instr
    assert "never from the wheel's folder directly" in instr
    for name in ("first-look", "model-slice", "review-diff", "change-guard", "refine-requirements"):
        assert f"'{name}'" in instr and name in SHIPPED


async def _async(x):
    return x


def test_each_skill_is_a_markdown_resource_with_the_files_text():
    async def go(c):
        listed = {str(r.uri): r for r in (await c.list_resources()).resources}
        texts = {n: (await c.read_resource(f"skill://deixon/{n}")).contents[0] for n in SHIPPED}
        return listed, texts
    listed, texts = _with_client(go)
    assert sorted(u for u in listed if u.startswith("skill://deixon/")) == [f"skill://deixon/{n}" for n in SHIPPED]
    for n in SHIPPED:
        assert listed[f"skill://deixon/{n}"].mime_type == "text/markdown"
        assert texts[n].text == (SKILLS_DIR / f"{n}.md").read_text()


def test_each_skill_is_a_prompt_with_the_files_text():
    async def go(c):
        names = [p.name for p in (await c.list_prompts()).prompts]
        got = (await c.get_prompt("skill-review-diff")).messages[0].content.text
        return names, got
    names, got = _with_client(go)
    assert sorted(n for n in names if n.startswith("skill-")) == [f"skill-{n}" for n in SHIPPED]
    assert got == skill_text("review-diff")


def test_read_skill_lists_then_reads_and_refuses_an_unknown_name():
    async def go(c):
        listed = json.loads((await c.call_tool("read_skill", {})).content[0].text)
        one = json.loads((await c.call_tool("read_skill", {"name": "start"})).content[0].text)
        bad = json.loads((await c.call_tool("read_skill", {"name": "../GOVERNANCE"})).content[0].text)
        return listed, one, bad
    listed, one, bad = _with_client(go)
    assert [s["name"] for s in listed["skills"]] == SHIPPED
    assert next(s for s in listed["skills"] if s["name"] == "start")["title"] == "starting a deixon run"
    assert one["text"] == skill_text("start") and one["uri"] == "skill://deixon/start"
    assert bad["refused"] == "UnknownSkill" and "start" in bad["reason"]


def test_read_skill_reports_a_content_hash_per_skill():
    import hashlib

    async def go(c):
        listed = json.loads((await c.call_tool("read_skill", {})).content[0].text)
        one = json.loads((await c.call_tool("read_skill", {"name": "start"})).content[0].text)
        return listed, one
    listed, one = _with_client(go)
    for s in listed["skills"]:
        assert s["sha256"] == hashlib.sha256(skill_text(s["name"]).encode()).hexdigest()
    assert one["sha256"] == hashlib.sha256(skill_text("start").encode()).hexdigest()


def test_an_unknown_or_path_like_name_is_refused():
    for name in ("nope", "../GOVERNANCE", "../skills/start", "skills/start", "start.md", ""):   # ../skills/start exists
        with pytest.raises(UnknownSkill):
            skill_text(name)


def test_begin_runs_routes_point_at_a_served_skill():
    for goal in ROUTES:
        r = route_for(goal)
        assert r["skill"] in SHIPPED
        assert r["skill_uri"] == f"skill://deixon/{r['skill']}"
        assert r["read_first"] == f'read_skill("{r["skill"]}")'


def test_read_skill_stays_when_checkers_are_missing():
    gated = build_server(prerequisite_problems=["Java 17 or later is required"])._tool_manager._tools
    assert "read_skill" in gated and "clone_boundary_report" not in gated


# ---------------------------------------------------------------- the literal skill pins and replay

SKILL_PINS = {
    "alloy-authoring": "a489e1d35059d889cf60e4a72985f05f9a44645039b4f4bc39c4f74c8aca17a5",
    "bot-team": "073d5c46ed9285a99a1a9918881daabca7b9d31a17872bf94db8d34b2ba408a8",
    "change-guard": "f0343ec7b5021360ff38244074e5009e862d0f840642c62d841ea534314c51a2",
    "first-look": "6fcb20b95938adbcd2a3c5ef46fa1d5f8f4fc23a680823a4cabdb4d08637d2e4",
    "issue-triage": "0822f8be0b8c762c934478755ad53e7212e628ccf75b53527251d55ed1f58760",
    "judge-setup": "b54bc74450488639041a9c8c5534fb257d0ddcef75560e18f28b63c6809c45ea",
    "model-slice": "bcf51ca73a32edf095e3f641ecb4ffa74abc029b8024540bfce70fd3015eff1a",
    "model-slice-go": "ce44cc8c681b6015031c3ad7f541014c6254e37dd7bd12a36ec489f9635a2123",
    "model-slice-java": "367f5cc5ffa892911ee6b26d77eaeb803f13f9206c6ed1fec6fbc7574db23857",
    "model-slice-node": "c87f2be508d91ad6da6fbe07339972c4f2bb7a64b933c89cc689669a018963dc",
    "model-slice-python": "db8f14281a24c01b80e4e8c738375f6018c6883efb4ee326c31e51b96a8aaa52",
    "refine-requirements": "cbf59aa412a6085ccaf6f758c3f2f05fc949c6088705f0efcf9406d3f52fa9d9",
    "refine-step-0": "fbc749e3a9dad5ddd4dbd292b6a581077a5b316052eedebb945a9dc673f67c18",
    "refine-step-1": "6561c6163cebf5f9d7a30d688202d1de76b65ded2b2e1b7db78012b6b58689ec",
    "refine-step-10": "cbf42a5c7702c93176288cc84041c977bae54a6c477181a3f6a7d6781dcbf768",
    "refine-step-11": "7ffa7b015ce1dff762a159ec5c148e2a0cf9672bf444fa9a305ef208758a5b3e",
    "refine-step-1b": "f8ed16a1b9771a0673dddda815b022d443c762404e6d05e17c32f294d9aa31d7",
    "refine-step-2": "395bd56c384ea479cc2058d815e75f15189cad13561679ddb2f825f2b53d03a5",
    "refine-step-3": "273a45fed21e72a9de7a03abd57a9169cd35bbfefd2247004f0f1fa8aeb93a78",
    "refine-step-3b": "c568bd118485a13365b85433931e1d48c77735008625334d93152693bd8a0f29",
    "refine-step-4": "cb7bbffce61a33c6428061fdd162987c7a08cb0e24cb4804f0db337d345fc312",
    "refine-step-5": "7cf0af8150afd5927345efbd13f72cc4eccc14df6242309cbb564cc0de97f4e6",
    "refine-step-5b": "d7f6fbfac36db4a1e3b30afb79f7d940357bae5dee897b66f58b8e6f3c4d41e0",
    "refine-step-6": "b48942df51b8ad3fa39ba13b962cfb99a94b12a0df2f4ee9ca4dea10a9c213c2",
    "refine-step-6b": "f0cabf3c536ace21591074d225ef3b96cc4c2ef359431b008fda100b241d1af7",
    "refine-step-7": "cb5f75c673f499de5d4dc8dfc927111137438790b662bf095cb9347af1779d67",
    "refine-step-7b": "d75ceaef839bcdd26f434f5e59cc30aa86bd96d196e7d18c5ce8eb20c547db05",
    "refine-step-8": "1c069139003a9a302e7d394272df584f781da1ead6f6f9b9b0072b9b76d4eba7",
    "refine-step-8b": "14dc12ef410ccd1d761928ec67713f10d741fd073800a83b8e1adc51879c6f8c",
    "refine-step-9": "242344a1a5d7485915a2eefbb6cc46456f4d7ec3589aa5efe54d3cd340f55eb0",
    "report-issue": "90922d2cf42f6e77d8c5d6aee60e31841a38ff99f1e3ef7813a8535afafd0f4f",
    "review-diff": "3a21b6ce14383e04f43e806291df4173ca71e3683747d5b104d1fa98f27bce32",
    "start": "e52dc9423e169e1bc6266891784fc509ca346e558ee6361fa9fd8fb28acd44da",
    "verify-fix": "56a6f49354655ce43bf33c1949915eab37aeaf442734ce7a0e06cec235158379",
    "workflow": "3f412c37f02168ea228655b11c39db3a1e156c84128c91f4458c2577d8170217",
}


def _skill_pin_problems(skills_dir) -> list[str]:
    root = Path(skills_dir)
    problems = []
    shipped = sorted(p.stem for p in root.glob("*.md"))
    if shipped != sorted(SKILL_PINS):
        problems.append(f"shipped skills {shipped} != pinned {sorted(SKILL_PINS)}")
    for name, pin in sorted(SKILL_PINS.items()):
        p = root / f"{name}.md"
        if not p.is_file():
            problems.append(f"missing skill file: {name}")
            continue
        got = hashlib.sha256(p.read_text(encoding="utf-8").encode()).hexdigest()
        if got != pin:
            problems.append(f"{name}: text digest {got} != pinned {pin}")
    return problems


def test_each_skill_text_matches_its_pinned_sha256():
    problems = _skill_pin_problems(SKILLS_DIR)
    assert problems == [], problems[0]


MUTATIONS = {
    "skill-text-edited-under-a-fixed-pin": {
        "rel": "skills/start.md",
        "old": "Goal: learn what the person is doing here with one question, then disappear behind the\n",
        "new": "Goal: learn what the person is doing here with one question, then disappear behind a person's\n",
        "test": "test_each_skill_text_matches_its_pinned_sha256",
    },
    "skill-unit-left-out-of-the-mapper": {
        "rel": "mcp/skills.py",
        "old": '    return sorted(p.stem for p in SKILLS_DIR.glob("*.md"))\n',
        "new": '    return sorted(p.stem for p in SKILLS_DIR.glob("*.md"))[:-1]   # mutation: one skill unit left out of the mapper\n',
        "test": "test_every_shipped_skill_is_served_and_nothing_else",
    },
}


def _assert_skill_pins_hold(skills_dir):
    problems = _skill_pin_problems(skills_dir)
    assert problems == [], problems[0]


_SERIAL = itertools.count()


def _mutant_skills_module(source_text, workspace):
    package = Path(workspace) / "deixon_engine"
    folder = package / "mcp"
    folder.mkdir(parents=True, exist_ok=True)
    skills_link = package / "skills"
    if not skills_link.exists():
        skills_link.symlink_to(SKILLS_DIR)
    unique = f"deixon_engine.mcp._skills_mutant_{next(_SERIAL)}"
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source_text, encoding="utf-8")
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


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {
        "skill-text-edited-under-a-fixed-pin",
        "skill-unit-left-out-of-the-mapper",
    }
    assert len(MUTATIONS) == 2
    for name, row in MUTATIONS.items():
        text = (Path(__file__).resolve().parents[1] / "src" / "deixon_engine" / row["rel"]).read_text()
        assert text.count(row["old"]) == 1, f"{name}: anchor matches {text.count(row['old'])} times"
        assert row["new"] != row["old"], name
        assert callable(globals().get(row["test"])), (name, row["test"])


def test_mutation_row_bites(tmp_path):
    for name, row in MUTATIONS.items():
        source = (Path(__file__).resolve().parents[1] / "src" / "deixon_engine" / row["rel"]).read_text()
        assert source.count(row["old"]) == 1
        if not row["rel"].startswith("skills/"):
            globals()[row["test"]]()
            healthy = _mutant_skills_module(source, tmp_path / name / "healthy")
            try:
                problems = _served_skill_problems(healthy.skill_names(), SHIPPED, healthy.SKILLS_DIR.name)
                assert problems == [], problems[0]
            finally:
                sys.modules.pop(healthy.__name__, None)
            mutant = _mutant_skills_module(source.replace(row["old"], row["new"], 1), tmp_path / name / "mutant")
            try:
                with pytest.raises(AssertionError):
                    problems = _served_skill_problems(mutant.skill_names(), SHIPPED, mutant.SKILLS_DIR.name)
                    assert problems == [], problems[0]
            finally:
                sys.modules.pop(mutant.__name__, None)
            continue
        _assert_skill_pins_hold(SKILLS_DIR)
        dst = tmp_path / name / "skills"
        shutil.copytree(SKILLS_DIR, dst)
        target = dst / Path(row["rel"]).name
        text = target.read_text()
        assert text.count(row["old"]) == 1
        target.write_text(text.replace(row["old"], row["new"], 1))
        with pytest.raises(AssertionError):
            _assert_skill_pins_hold(dst)
