"""One end-to-end proof per MCP capability type, over a real spawned server.

Tools (sync and async), prompts, resources, elicitation, plus a tripwire
asserting the server never emits a sampling request during a representative
session. Small by design: six tests, each one capability.
"""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(os.environ.get("DX_SKIP_STDIO") == "1", reason="opt-out for constrained runners")

#: The hermetic run pool, same numbers as ``tests/test_mcp_tool_contract.py::POOL_ENV`` (see its
#: comment for the why): every server child admits against a fixture-local pool, so a host below
#: the product's 17,860 MiB floor answers ``VolumeTooFull`` here no more than it does there.
POOL_ENV = {
    "DX_POOL_SLOTS": "6",
    "DX_RUN_TMP_MB": "256",
    "DX_RUN_TMP_ENTRIES": "200000",
    "DX_RUN_TMP_TICK": "5",
    "DX_TMP_RATE_MBPS": "8",
    "DX_KEPT_MB": "320",
    "DX_HOST_RESERVE_MB": "1",
    "DX_TMP_POOL_GB": "2",
    "DX_POOL_WAIT": "0",
}


def _pool_env(home: Path) -> dict[str, str]:
    """The hermetic pool rooted at ``home``: its pool, ledger and locks, nothing of the host's."""
    return {"DX_HOME": str(home), "DEIXON_RUN_POOL": str(home / "tmp"), **POOL_ENV}


def _session(home: Path, **callbacks):
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    params = StdioServerParameters(command=sys.executable, args=["-m", "deixon_engine.mcp"],
                                   env={**os.environ, "PYTHONPATH": str(ROOT / "src"),
                                        "DX_MEM_LIMIT_MB": "0", **_pool_env(home)},
                                   cwd=str(ROOT))
    return stdio_client(params), ClientSession, callbacks


def _run(coro):
    return asyncio.run(coro)


def test_tools_list_and_call(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "capability tests run outside a run")

    async def go():
        make_client, ClientSession, _ = _session(tmp_path / "pool-home")
        async with make_client as (read, write):
            async with ClientSession(read, write) as s:
                await s.initialize()
                names = {t.name: t for t in (await s.list_tools()).tools}
                assert "clone_boundary_report" in names and "root" in names[
                    "clone_boundary_report"].input_schema.get("properties", {})
                out = await s.call_tool("open_questions", {"root": str(tmp_path)})
                assert not out.is_error
                return json.loads(out.content[0].text)
    assert _run(go()) == {"open": [], "next": "none open; re-run refine_done"}


def test_async_tool_completes(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.repro import FindingLog
    note_stateless(str(tmp_path), "capability tests run outside a run")
    idx = FindingLog(tmp_path).report(title="maybe", status="model-level finding", subject="S",
                                      property="P", catalogue="data-consistency")["index"]

    async def go():
        make_client, ClientSession, _ = _session(tmp_path / "pool-home")
        async with make_client as (read, write):
            async with ClientSession(read, write) as s:
                await s.initialize()
                out = await s.call_tool("withdraw_finding", {"root": str(tmp_path),
                                                              "finding": str(idx),
                                                              "reason": "retracted"})
                assert not out.is_error
                return json.loads(out.content[0].text)
    assert _run(go())["withdrawn"]["withdraws"] == idx


def test_prompts_list_and_get(tmp_path):
    from test_mcp_skills import SHIPPED
    from deixon_engine.mcp.skills import skill_text

    async def go():
        make_client, ClientSession, _ = _session(tmp_path / "pool-home")
        async with make_client as (read, write):
            async with ClientSession(read, write) as s:
                await s.initialize()
                names = [p.name for p in (await s.list_prompts()).prompts]
                got = (await s.get_prompt("skill-review-diff", {})).messages[0].content.text
                return names, got
    names, got = _run(go())
    assert sorted(n for n in names if n.startswith("skill-")) == [f"skill-{n}" for n in SHIPPED]
    assert got == skill_text("review-diff")


def test_resources_list_and_read(tmp_path):
    from test_mcp_skills import SHIPPED, SKILLS_DIR

    async def go():
        make_client, ClientSession, _ = _session(tmp_path / "pool-home")
        async with make_client as (read, write):
            async with ClientSession(read, write) as s:
                await s.initialize()
                listed = {str(r.uri): r for r in (await s.list_resources()).resources}
                text = (await s.read_resource("skill://deixon/first-look")).contents[0].text
                return listed, text
    listed, text = _run(go())
    assert sorted(u for u in listed if u.startswith("skill://deixon/")) == [
        f"skill://deixon/{n}" for n in SHIPPED]
    assert listed["skill://deixon/first-look"].mime_type == "text/markdown"
    assert text == (SKILLS_DIR / "first-look.md").read_text()


def test_elicitation_round_trip(tmp_path):
    import mcp.types as mt
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.refine.questions import QuestionLog
    note_stateless(str(tmp_path), "capability tests run outside a run")
    seen = []

    async def person(ctx, params):
        seen.append(params.message)
        return mt.ElicitResult(action="accept", content={"answer": "yes, shared"})

    async def go():
        make_client, ClientSession, _ = _session(tmp_path / "pool-home")
        async with make_client as (read, write):
            async with ClientSession(read, write, elicitation_callback=person) as s:
                await s.initialize()
                out = await s.call_tool("ask_user", {"root": str(tmp_path), "kind": "custom",
                                                     "question": "Is the pool shared?",
                                                     "requirement_ids": ["R1"]})
                assert not out.is_error
                return json.loads(out.content[0].text)
    out = _run(go())
    assert out["status"] == "answered" and out["answer"] == "yes, shared", out
    assert seen and "Is the pool shared?" in seen[0]
    assert QuestionLog(tmp_path).questions()[out["id"]].status == "answered"


def test_server_never_requests_sampling(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "capability tests run outside a run")
    sampled = []

    async def tripwire(ctx, params):
        sampled.append(params)
        raise RuntimeError("server requested sampling")

    async def go():
        make_client, ClientSession, _ = _session(tmp_path / "pool-home")
        async with make_client as (read, write):
            async with ClientSession(read, write, sampling_callback=tripwire) as s:
                await s.initialize()
                await s.list_tools()
                await s.call_tool("open_questions", {"root": str(tmp_path)})
                await s.list_prompts()
                await s.list_resources()
    _run(go())
    assert sampled == []


def _engine_src() -> Path:
    """The ``src`` directory of the engine package this test process imported."""
    import deixon_engine
    return Path(deixon_engine.__file__).parents[1]


_TOOLS_LIST_SCRIPT = """\
import asyncio
import json
from pathlib import Path

import deixon_engine
from deixon_engine.mcp.server import build_server


async def main():
    server = build_server(prerequisite_problems=[])
    names = [tool.name for tool in await server.list_tools()]
    print(json.dumps({"names": names, "src": str(Path(deixon_engine.__file__).parents[1])}))


asyncio.run(main())
"""


def _tools_list_order(src: Path, seed: int) -> list[str]:
    """The served tools/list order from one fresh interpreter with PYTHONHASHSEED=seed."""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHASHSEED")}
    env["PYTHONPATH"] = str(src)
    env["PYTHONHASHSEED"] = str(seed)
    env["DX_MEM_LIMIT_MB"] = "0"
    proc = subprocess.run([sys.executable, "-c", _TOOLS_LIST_SCRIPT], cwd=str(ROOT), env=env,
                          capture_output=True, text=True, timeout=180)
    assert proc.returncode == 0, f"the listing child failed: {proc.stderr[-2000:]}"
    got = json.loads(proc.stdout.strip().splitlines()[-1])
    assert Path(got["src"]).resolve() == src.resolve(), f"the child imported from {got['src']}, not {src}"
    return got["names"]


def _probe_tools_list_order(src: Path) -> None:
    """The named test's assertion: two processes with different hash seeds serve the same tools/list order."""
    first = _tools_list_order(src, 0)
    second = _tools_list_order(src, 1)
    assert first, "the server listed no tools"
    assert first == second, (
        f"tools/list order depends on the process: seed 0 starts {first[:5]}, seed 1 starts {second[:5]}")


def test_tools_list_order_is_identical_in_two_processes():
    """Two processes with different hash seeds serve tools/list in the same order (no set iteration order)."""
    _probe_tools_list_order(_engine_src())


HERE = Path(__file__).resolve()

#: Rule 12's replay: (file under the engine package, exact old text, replacement, named test that must fail).
#: Wrapping the server's list_tools to iterate a set of names makes the served tools/list order follow
#: PYTHONHASHSEED, so two processes disagree on the listing order.
MUTATIONS = {
    "tools-list-sorted-by-a-set": (
        "mcp/server.py",
        "    server.tool = _refusing_tools(server.tool)\n",
        "    server.tool = _refusing_tools(server.tool)\n"
        "    _registered_tools = server.list_tools\n\n"
        "    async def _list_tools_sorted_by_a_set():\n"
        "        _tools = await _registered_tools()\n"
        "        _by_name = {t.name: t for t in _tools}\n"
        "        return [_by_name[n] for n in set(_by_name)]  # mutation: a set decides the order\n\n"
        "    server.list_tools = _list_tools_sorted_by_a_set\n",
        "test_tools_list_order_is_identical_in_two_processes",
    ),
}


def test_mutations_are_one_row_with_a_unique_anchor_and_a_named_test():
    assert set(MUTATIONS) == {"tools-list-sorted-by-a-set"}
    assert len(MUTATIONS) == 1
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        source = (ROOT / "src" / "deixon_engine" / rel).read_text(encoding="utf-8")
        assert source.count(old) == 1, f"{name}: anchor matches {source.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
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
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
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
    """The row makes the listing order follow a set and fails its test; an unpatched copy passes the control."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control_name = next(iter(MUTATIONS.values()))[3]
    control = _pytest(control_name, _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {control_name}: {_summary(control.stdout)}")
    assert control.returncode == 0, (
        f"the harness fails the control without any mutation: {_summary(control.stdout)}\n"
        f"{control.stdout[-3000:]}\n{control.stderr[-2000:]}")
    assert survived == [], survived
