"""Adversarial inputs: what a caller sees when the value it sends is not the value the tool documents.

Three families, one file, because they are one claim: a tool that accepts the wrong thing quietly is
worse than one that refuses it loudly.

* **A malformed input is refused, and refused in the shape the caller can branch on.** For each public
  input object below -- a share, a page number, a list of skipped proposals, a source kind, a report
  object, a skill name, a reading -- the malformed value is what the tool's own docstring rules out
  (a share of survivors over 1, a page past the last page, a map where the docstring says a LIST and
  never a map, a source kind that is not one of the three, a report that names nothing, an object
  where a name is expected). The oracle is that documented contract, never a constant read back out of
  the module: the test states the bound in words, sends a value outside it, and requires either the
  ``{"refused": ..., "reason": ...}`` body the server documents for an expected failure or, for a
  value of the wrong *type*, the schema rejection naming the field. Never a traceback, never a
  silent pass, never a stored setting.
* **A parser fed a line it cannot read must not answer clean.** The class is fail-open: a parser that
  drops the unparsable entry reports a smaller, cleaner world than it was given. Each test below
  asserts that the unreadable input is *visible* in the answer -- named in ``unparsed_files``, named
  by its line number in a refusal, counted in ``sub_headings``, named as missing by the reading's own
  gate -- and that the answer is not a clean empty result.
* **A refusal that is part of a tool's contract arrives through the protocol.** Not a direct function
  call: a spawned ``python -m deixon_engine.mcp`` and a real ``tools/call``, because a refusal proven
  only in-process has not been proven to survive the one hop a user's agent actually takes. The tools
  chosen are the ones whose refusal is a precondition of the work rather than an edge: the review
  (``review_commits``), the change admission (``gate_hook``, ``override_block``), the finding
  contract's ruling (``record_disposition``, ``report_finding``) and the spec waiver
  (``waive_property``).

Both directions per GOVERNANCE.md Rule 2: each fault is refused and then the same call with the fault
removed is accepted (``test_a_share_inside_the_bound_is_stored``, ``test_the_same_thread_reads_when
_its_headings_carry_a_mark``, ``test_the_same_boundary_report_parses_a_file_it_can_read``,
``test_a_complete_report_passes_the_report_gate``), because a refusal nobody saw open and a gate nobody
saw fire are both assumed.

**A value no tool can resolve, and the refusal it must produce.** A caller's own string can name
nothing: a spec or repository path that is not a file, and a ``view`` outside the three orders
``propose_slices`` sorts by. A tool that hands one to its engine shows the caller the engine's Python
error, which a branch on ``{"refused": ...}`` cannot see; each of the four resolves its input the way
its siblings do (``_paths``/``resolve_spec_path``, the refusal funnel, and git's own words from the
export step) and the refusal leaves as the documented body. The same export step leaves
``golden_run`` and ``golden_approve`` -- the two siblings of ``golden_review`` that had no funnel -- by
the documented body too, so all four golden tools answer a repository or revision git cannot read rather
than raising into an execution error. Since main landed its ``that_refuses`` floor
(``tests/test_tool_refusal_boundary.py``), that floor answers a bare ``Refusal`` for every tool alike;
these handlers keep their own funnels because what differs below the floor is the refusal's wording
(the resolver names the path, the view names the three) and, for ``golden_approve``, the ``run_dir``
its answer still carries -- the ``_handler`` probes below measure the handler under the floor, the
protocol tests the floor's answer over a spawned server.
``test_a_missing_model_path_is_refused_by_name`` is their control -- the same input object on a sibling
tool that always resolved it -- so the family is a comparison and not a complaint, and
``test_the_same_input_where_it_exists_reaches_the_engine`` is the other direction per tool: the same call
with the fault removed reaches the engine and comes back with the engine's own answer, never a refusal. A
resolver that refused every path, or a view check that refused every view, passes the refusal test and
fails that one.

``MUTATIONS`` at the bottom is the executable break-verification (fleet rule 12): one row per check a
family depends on, each a textual patch over one module of a **copy**, each measured against a probe
that must pass on the shipped source and fail under the patch. ``test_every_row_bites`` drives them.
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import itertools
import json
import os
import shutil
import subprocess
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(os.environ.get("DX_SKIP_STDIO") == "1", reason="opt-out for constrained runners")

#: One tool call is one process: generous enough for a cold interpreter on a loaded machine.
CALL_TIMEOUT = 240.0

#: The hermetic run pool, same numbers as ``tests/test_mcp_tool_contract.py::POOL_ENV`` (see its
#: comment for the why): every spawned server admits against a fixture-local pool, so a host below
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


@pytest.fixture(autouse=True)
def _hermetic_pool(tmp_path):
    """Serve this test's spawned servers from a fixture-local run pool, restoring the host's knobs after.

    The forty-odd ``call``/``calls`` sites share two helpers with no pool argument; threading one
    through every assertion would bury the family, so the pool rides the environment the spawned
    servers inherit.  Function-scoped with a restore, so no other file in the worker sees it.
    """
    saved = {key: os.environ.get(key) for key in ("DX_HOME", "DEIXON_RUN_POOL", *POOL_ENV)}
    home = tmp_path / "pool-home"
    os.environ.update({"DX_HOME": str(home), "DEIXON_RUN_POOL": str(home / "tmp"), **POOL_ENV})
    try:
        yield home
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


# --------------------------------------------------------------------------------------------- the protocol

def _server_parameters():
    """The spawned server, exactly as an agent's client starts it."""
    from mcp.client.stdio import StdioServerParameters
    return StdioServerParameters(command=sys.executable, args=["-m", "deixon_engine.mcp"],
                                 env={**os.environ, "PYTHONPATH": str(ROOT / "src"), "DX_MEM_LIMIT_MB": "0"},
                                 cwd=str(ROOT))


def _as_caller_sees_it(result) -> dict:
    """One ``tools/call`` result, flattened to the two shapes a caller can branch on.

    ``{"error": text}`` is what a value of the wrong type produces: the server answered with an error
    result and the text names the field. Anything else the server answered is its JSON body --
    ``{"refused": ..., "reason": ...}`` for an expected failure, a result dict otherwise.
    """
    text = "".join(getattr(block, "text", "") for block in (result.content or []))
    if result.is_error:
        return {"error": text.strip()}
    return json.loads(text)


async def _call_many(pairs: list[tuple[str, dict]], timeout: float, person=None) -> list[dict]:
    """Several calls through **one** spawned server: a fixture's setup and the call under test.

    ``person`` is the client's answer to an elicitation: without one the server records every question as
    open, so a gate that needs the person's yes can only be seen to refuse. With one, the accepted
    direction of those gates is reachable through the protocol like any other.
    """
    from mcp.client.session import ClientSession
    from mcp.client.stdio import stdio_client

    async with asyncio.timeout(timeout):
        async with stdio_client(_server_parameters()) as (read, write):
            async with ClientSession(read, write, elicitation_callback=person) as client:
                await client.initialize()
                return [_as_caller_sees_it(await client.call_tool(tool, arguments)) for tool, arguments in pairs]


def calls(*pairs: tuple[str, dict], timeout: float = CALL_TIMEOUT, person=None) -> list[dict]:
    """Call one or more tools over the protocol, in order, in one session."""
    return asyncio.run(_call_many(list(pairs), timeout, person=person))


def call(tool: str, arguments: dict, timeout: float = CALL_TIMEOUT, person=None) -> dict:
    """Call one tool over the protocol."""
    return calls((tool, arguments), timeout=timeout, person=person)[0]


def the_person(says: str = "yes"):
    """An MCP client that answers elicitation: the person a gate waits for, in the words the form takes."""
    from mcp import types as mt

    async def answer(ctx, params):
        return mt.ElicitResult(action="accept", content={"answer": says})

    return answer


# --------------------------------------------------------------------------------------------- the assertions

def refused(answer: dict, name: str | None = None) -> str:
    """The answer is an expected failure: the documented ``refused``/``reason`` body, and nothing else.

    A body that carries no ``refused`` key is a *result*: either a silent pass or a crash the caller
    must read as a Python message. Both are the failure this family exists to catch, so the assertion
    prints the whole answer.
    """
    assert "refused" in answer, f"no refusal reached the caller: {answer}"
    if name is not None:
        assert answer["refused"] == name, f"refused as {answer['refused']!r}, not {name!r}: {answer}"
    reason = str(answer["reason"])
    assert reason.strip(), f"a refusal with no reason: {answer}"
    assert "Traceback (most recent call last)" not in reason, f"a traceback reached the caller: {answer}"
    return reason


def rejected(answer: dict, field: str) -> str:
    """The answer is a schema rejection that names ``field``: a value of the wrong type never runs."""
    assert "error" in answer, f"the server accepted a value of the wrong type: {answer}"
    text = answer["error"]
    assert field in text, f"the rejection does not name {field!r}: {text}"
    assert "Traceback (most recent call last)" not in text, f"a traceback reached the caller: {text}"
    return text


def accepted(answer: dict) -> dict:
    """The answer is a plain result: no refusal, no error. The other direction of every gate below."""
    assert "refused" not in answer and "error" not in answer, f"the call was refused: {answer}"
    return answer


# --------------------------------------------------------------------------------------------- the fixtures

SOURCE = "def total(xs):\n    return sum(xs)\n"
BROKEN = "def total(xs):\n    return sum(xs\n"          # a line the reader cannot parse
REQUIREMENTS = "R1. Employees submit expenses.\nR2. Managers approve expenses.\n"

#: Two headings that look like messages and carry nothing a message is recognised by: no id, no
#: address, no date. The parser must not read them as one clean message.
THREAD_UNMARKED = ("# A conversation\n"
                   "\n"
                   "## first reply\n"
                   "hello there\n"
                   "\n"
                   "## second reply\n"
                   "world\n")

#: One heading that carries a date, and then one that carries nothing: the second cannot be read as a
#: message, so it must be counted as a sub-heading rather than dropped.
THREAD_MIXED = ("# A conversation\n"
                "\n"
                "## 2026-01-01 reply one\n"
                "hello there\n"
                "\n"
                "## nothing that parses\n"
                "world\n")


def tree(tmp_path: Path, files: dict[str, str] | None = None) -> Path:
    """A tree the run gate lets through, with the files a family needs written into it."""
    root = tmp_path / "tree"
    root.mkdir(parents=True, exist_ok=True)
    for rel, text in (files or {"app.py": SOURCE}).items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "an adversarial test makes one tool call and reads the answer")
    return root


def git_repo(path: Path) -> Path:
    """A committed git repository: the ``repo`` argument the review and golden tools take."""
    path.mkdir(parents=True, exist_ok=True)
    (path / "pkg").mkdir(exist_ok=True)
    (path / "pkg" / "__init__.py").write_text("")
    (path / "pkg" / "counter.py").write_text(SOURCE)

    def git(*arguments: str) -> None:
        subprocess.run(["git", "-C", str(path), *arguments], check=True, capture_output=True, text=True)

    git("init", "-q")
    git("add", "-A")
    git("-c", "user.email=a@example.com", "-c", "user.name=a", "commit", "-qm", "one")
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(path), "an adversarial test makes one tool call and reads the answer")
    return path


def thread_tree(tmp_path: Path) -> Path:
    """A tree the thread reader is chosen for: both thread files, and the person's yes recorded."""
    root = tree(tmp_path, {"thread-unmarked.md": THREAD_UNMARKED, "thread-mixed.md": THREAD_MIXED})
    enabled = call("set_integration", {"root": str(root), "name": "thread", "enabled": True})
    accepted(enabled)
    return root


#: One clause header and two statements of shared state under a lock: the shape the finding contract calls a
#: code unit, so a record minted from it resolves against the tree it names.
CONTRACT_SOURCE = ('import threading\n'
                   '\n'
                   'LOCK = threading.Lock()\n'
                   'BALANCE = {"amount": 0}\n'
                   '\n'
                   '\n'
                   'def withdraw(amount):\n'
                   '    with LOCK:\n'
                   '        BALANCE["amount"] += amount\n'
                   '        print(BALANCE["amount"])\n')

#: An active specs-R comes from the workflow fixtures' module and cfg, copied in as files.
SPECS_R = Path(__file__).resolve().parent / "fixtures" / "workflow_scenarios" / "vacuous-carry" / "specs-r"

#: A TLA+ interface a comparison can read, and an Alloy model with the requirements it carries: the real
#: inputs the accepted direction of the four-tool family sends, as fixtures the engine can answer.
COMPOSITION = Path(__file__).resolve().parent / "fixtures" / "composition"
REFINE = Path(__file__).resolve().parent / "fixtures" / "refine"


def spec_pair(tmp_path: Path) -> dict:
    """The arguments ``assumption_check`` takes for a comparison it can run: one interface, itself as the
    published one, and the constant it declares assigned -- a real input, not a resolver fault."""
    specs = tmp_path / "specs"
    specs.mkdir()
    shutil.copy(COMPOSITION / "assumed" / "Billing_Iface.tla", specs / "Billing_Iface.tla")
    return {"assumed": str(specs / "Billing_Iface.tla"), "published": str(specs / "Billing_Iface.tla"),
            "constants": {"OrderIds": "{o1, o2}"}}


def refine_pair(tmp_path: Path) -> Path:
    """A tree holding a model and the requirements it carries: the pair ``pin_feature`` pins, and a pair the
    refine done-gate passes (the fixture the refine suite pins)."""
    return tree(tmp_path, {name: (REFINE / name).read_text() for name in ("library.als", "library.md")})


def contract_tree(tmp_path: Path) -> Path:
    """A tree a finding can be filed in: the witness folder exists, and nothing else is owed."""
    root = tree(tmp_path, {"shop.py": CONTRACT_SOURCE})
    (root / "witness").mkdir(exist_ok=True)
    return root


def finding_arguments(root: Path) -> dict:
    """One code-mode finding that meets the contract, so the store holds a record a ruling can key on."""
    from deixon_engine.findings import contract as C
    encode = C.encode(CONTRACT_SOURCE, "withdraw")
    return {"root": str(root), "mode": "code", "unit": {"path": "shop.py", "function": "withdraw"},
            "basis": "confirmed", "catalogue": "db-read-modify-write",
            "locator": {"kind": "sites", "path": [2, 3], "span_digest": C.span_digest(encode, [2, 3]),
                        "probes": encode.probes},
            "witness": {"artifact": "witness/w.bin", "digest": "a" * 64, "scope": "threads=2"},
            "confirm_ref": {"checker": "confirm_counterexample", "scope": "threads=2", "tree": "head"},
            "title": "a lost update in withdraw", "round": "r1"}


def specs_r_tree(tmp_path: Path) -> Path:
    """A tree with an active specs-R: its @req obligations are what a waiver names."""
    root = tree(tmp_path, {f"specs-r/{name}": (SPECS_R / name).read_text()
                           for name in ("Vault.tla", "Vault.cfg", "requirements.md")})
    from deixon_engine.workflow.active import record_active
    record_active(root, module=str(root / "specs-r" / "Vault.tla"),
                  cfg=str(root / "specs-r" / "Vault.cfg"),
                  requirements=str(root / "specs-r" / "requirements.md"))
    return root


def blocked_tree(tmp_path: Path) -> Path:
    """A tree where a merge-gate BLOCK stands: a verdict the gate recorded, and no PASS over it."""
    root = tree(tmp_path)
    from deixon_engine.workflow.blocks import record as record_verdict
    record_verdict(root, "a" * 64, "BLOCK", ["no intent record covers this change"], "baseline")
    return root


# ================================================================================= family 1: malformed inputs
#
# Each test sends one value the object's own documentation rules out and states the answer the caller
# must see. The bound is written in the assertion, not read out of the module it guards.


def test_a_share_over_one_is_refused_by_its_bound(tmp_path):
    """``depth_fraction`` is "a share in (0, 1]" (the release policy uses 0.10-0.25, and any other share in
    the bound is stored like those): a share of a population is at most the whole of it, so a value over 1
    is not a share however numeric it is, and neither is zero. The boundaries are literals here, so the
    test fails if the bound is widened (``0 < v <= 2``) or either end is dropped -- the literals, not the
    module's own message, are the oracle."""
    root = tree(tmp_path)
    for value in (1.0000001, 0):
        reason = refused(call("set_scan_policy", {"root": str(root), "depth_fraction": value}))
        assert "depth_fraction" in reason, reason
    assert not (root / ".deixon" / "policy.yaml").exists(), "a refused setting was written anyway"
    # the whole of the population is still a share, and so is any share inside the bound: both are stored
    for value in (1.0, 0.5):
        stored = accepted(call("set_scan_policy", {"root": str(root), "depth_fraction": value}))
        assert stored["status"] == "stored", stored
        assert stored["first_look"]["depth_fraction"] == value, stored


def test_a_share_inside_the_bound_is_stored(tmp_path):
    """The other direction: the same call with a value the bound admits is stored and in force."""
    root = tree(tmp_path)
    answer = accepted(call("set_scan_policy", {"root": str(root), "depth_fraction": 0.15}))
    assert answer["status"] == "stored", answer
    assert answer["first_look"]["depth_fraction"] == 0.15, answer


def test_a_word_where_a_number_belongs_is_refused_by_the_field(tmp_path):
    """A number parameter given a word: the schema rejection names the field, and nothing runs."""
    root = tree(tmp_path)
    text = rejected(call("set_scan_policy", {"root": str(root), "depth_fraction": "half"}), "depth_fraction")
    assert "number" in text.lower(), text


def test_a_map_where_the_documented_list_belongs_is_refused_by_the_field(tmp_path):
    """``choose_slices`` documents ``skipped`` as "a LIST of ``{"id": ..., "reason": ...}``, never a map
    from id to reason": the map is the shape a caller reaches for first, so it must be refused."""
    root = tree(tmp_path)
    answer = call("choose_slices", {"root": str(root), "chosen": [], "skipped": {"p1": "because"}})
    text = rejected(answer, "skipped")
    assert "list" in text.lower(), text


def test_a_page_past_the_last_is_refused_when_the_thread_is_chosen(tmp_path):
    """The block run needs a begun run at its root. With the thread reader chosen, a page number past the
    last page is refused by the file's own page count rather than answered with an empty page that
    reads as "no rows"."""
    root = thread_tree(tmp_path)
    reason = refused(call("read_thread_source", {"root": str(root), "path": "thread-mixed.md", "page": 10 ** 9}))
    assert "1000000000" in reason, reason
    assert "page" in reason, reason


def test_an_unknown_source_kind_is_refused_naming_the_three(tmp_path):
    """``read_sdd_source``'s documented kinds are ``spec-kit``, ``kiro`` and ``openspec``: a kind outside
    them must be refused with the three named, so the caller can pick one."""
    root = tree(tmp_path)
    reason = refused(call("read_sdd_source", {"root": str(root), "kind": "no-such-source"}))
    for known in ("spec-kit", "kiro", "openspec"):
        assert known in reason, f"{known!r} not named in {reason!r}"


def test_an_empty_report_does_not_pass_the_report_gate(tmp_path):
    """``check_review_report`` records a *passing* report; a report that names nothing is not one. A review
    of a tree against itself owes no sentence -- no property breaks or restores, no client is out of the
    clone -- so the one thing an empty object leaves out is the list of touched proposals: the gate must
    fail it, and the reason must say that is what is missing."""
    root = tree(tmp_path)
    answer = accepted(call("check_review_report", {"base_root": str(root), "head_root": str(root),
                                                   "service": "shop", "report": {}}))
    assert answer["pass"] is False, f"an empty report passed the gate: {answer}"
    assert answer["reasons"], f"a failed report with no reason: {answer}"
    assert any("touched" in str(reason) for reason in answer["reasons"]), \
        f"the reasons do not say the touched list is what is missing: {answer}"


def test_a_complete_report_passes_the_report_gate(tmp_path):
    """The other direction of the same gate: that review owes nothing else, so the report that names the
    touched proposals -- none, this tree introduced none -- passes, with no reason against it."""
    root = tree(tmp_path)
    answer = accepted(call("check_review_report", {"base_root": str(root), "head_root": str(root),
                                                   "service": "shop", "report": {"touched": []}}))
    assert answer["pass"] is True, f"a complete report did not pass the gate: {answer}"
    assert answer["reasons"] == [], answer["reasons"]


def test_a_report_that_quotes_its_entry_passes_the_report_gate(tmp_path):
    """The passing report above is the empty pass: a tree reviewed against itself owes no sentence, so the
    gate is never seen accepting one. Here the review breaks a property -- the shop fixture's lost update,
    the change the review-report suite reviews -- so the report owes an entry, and the gate must pass it.

    The report is the one an agent writes from the review's answer: the property it broke, the
    counterexample's own scenario, and a sentence quoting the claim. A gate that only ever accepted the empty
    report fails here, and so does a gate that never looked at an entry."""
    from test_change_review import _fix_the_lost_update
    from test_review_report import _trees
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.review.diff import review
    fixed, buggy = _trees(tmp_path)
    _fix_the_lost_update(fixed)
    note_stateless(str(fixed), "an adversarial test makes one tool call and reads the answer")
    out = review(fixed, buggy, service="shop", profile="prod")
    broken = out["implications"][0]
    assert broken["effect"] == "breaks" and broken["claim"], broken
    touched = sorted([p for p in (out["touched_proposals"] or {}).get("proposals") or []
                      if p.get("origin") in ("introduced", "touched")],
                     key=lambda p: (p.get("origin") != "introduced", p["id"]))
    report = {"entries": [{"spec": broken["spec"], "property": broken["property"],
                           "effect": broken["effect"],
                           "sentence": f"Two shoppers take the last unit. {broken['claim']}",
                           "scenario": (broken["counterexample"] or {}).get("scenario") or ""}],
              "touched": [{"id": p["id"]} for p in touched]}
    answer = accepted(call("check_review_report", {"base_root": str(fixed), "head_root": str(buggy),
                                                   "service": "shop", "report": report,
                                                   "profile": "prod"}))
    assert answer["pass"] is True, f"a report that quotes its entry did not pass: {answer}"
    assert answer["reasons"] == [], answer["reasons"]
    assert answer["reviewed"]["breaks"] == ["NoOversell"], answer


def test_an_object_where_a_skill_name_belongs_is_refused_by_the_field():
    """``read_skill``'s ``name`` is a skill's name: an object is not one, and the rejection names it."""
    rejected(call("read_skill", {"name": {}}), "name")


def test_an_unknown_skill_name_is_refused_listing_the_skills():
    """A name the skill set does not hold is refused with the set printed, never an empty read."""
    reason = refused(call("read_skill", {"name": "no-such-skill"}))
    assert "start" in reason, reason


def test_a_reading_that_is_not_a_reading_is_refused(tmp_path):
    """``record_reading`` takes a reader's JSON answer. An object with no ``items`` and a string that is
    not JSON are both refused by the shape the reading must have, not stored as an answer."""
    root = tree(tmp_path, {"req.md": REQUIREMENTS})
    brief = accepted(call("reader_brief", {"root": str(root), "kind": "restate",
                                           "requirements": str(root / "req.md")}))
    assert brief["nonce"], brief
    answers = calls(
        ("record_reading", {"root": str(root), "requirements": str(root / "req.md"), "reading": {}}),
        ("record_reading", {"root": str(root), "requirements": str(root / "req.md"), "reading": "not json"}),
    )
    assert "items" in refused(answers[0], "ReadingRefused"), answers[0]
    assert "JSON" in refused(answers[1], "ReadingRefused"), answers[1]


def _manifest_pins() -> dict:
    """The well-formed manifest field values the malformed-manifest case varies one field of."""
    return dict(profile="peer-kex-race", owner="owner",
                tree={"repo": "example/project", "sha": "a" * 40, "source_sha256": "b" * 64,
                      "snapshot": "fixture.tar.gz"},
                fix={"sha": "c" * 40, "match": "exact", "source": "upstream"},
                actors={"entry": "fx.Session.receive", "publisher": "fx.Session.start",
                        "writer": "fx.Session.write", "sink": "fx.Session.handle",
                        "implementer": "implementer"},
                model={"module": "Slice", "spec_sha256": "d" * 64})


def test_a_manifest_with_a_non_integer_sink_line_is_refused(tmp_path):
    """A manifest is a public input object: a sink line of the wrong type is refused by the contract
    check with a typed error and a message naming it, while a well-formed manifest is accepted."""
    from deixon_engine.security.manifest import Manifest, ManifestError
    root = tmp_path / "manifest"
    root.mkdir()
    created = Manifest.create(root, "well-formed", sink={"file": "Session.java", "line": 10},
                              **_manifest_pins())
    assert created.data["sink"]["line"] == 10
    with pytest.raises(ManifestError, match="sink needs a file and an integer line"):
        Manifest.create(root, "malformed", sink={"file": "Session.java", "line": "ten"},
                        **_manifest_pins())


# ==================================================================================== family 2: fail-open


def test_an_unparsable_file_is_named_in_the_boundary_report(tmp_path):
    """The clone's boundary report carries a denominator, so a file the index could not parse has to be
    named: a report that counts it as read is the fail-open shape -- a smaller world reported as the
    whole one."""
    root = tree(tmp_path, {"app.py": SOURCE, "broken.py": BROKEN})
    answer = accepted(call("clone_boundary_report", {"root": str(root)}))
    named = answer["unparsed_files"]
    assert any(entry.startswith("broken.py:") for entry in named), f"the unparsable file is not named: {named}"
    assert answer["size"]["unparsed_files"] == 1, answer["size"]
    assert "unparsed" in answer["denominator"], answer["denominator"]


def test_the_same_boundary_report_parses_a_file_it_can_read(tmp_path):
    """The other direction: the same report on the same tree with the unparsable line fixed names nothing."""
    root = tree(tmp_path, {"app.py": SOURCE, "broken.py": SOURCE})
    answer = accepted(call("clone_boundary_report", {"root": str(root)}))
    assert answer["unparsed_files"] == [], answer["unparsed_files"]
    assert answer["size"]["unparsed_files"] == 0, answer["size"]


def test_a_thread_whose_headings_carry_nothing_is_refused_by_line(tmp_path):
    """A markdown file whose heading lines carry no id, address or date cannot be read as a ledger of
    messages. The refusal names the lines it could not read, so the unparsable input is visible; a body
    of one row reading "the whole file" would be the fail-open answer."""
    root = thread_tree(tmp_path)
    reason = refused(call("read_thread_source", {"root": str(root), "path": "thread-unmarked.md"}))
    assert "lines 3, 6" in reason, reason


def test_a_heading_it_cannot_read_is_counted_not_dropped(tmp_path):
    """One heading carries a date and one carries nothing: the unreadable one is counted as a sub-heading
    with its line number, so the ledger says how much of the file it did not read."""
    root = thread_tree(tmp_path)
    answer = accepted(call("read_thread_source", {"root": str(root), "path": "thread-mixed.md"}))
    assert answer["messages"] == 1, answer["messages"]
    assert answer["sub_headings_count"] == 1, answer
    assert [row["line"] for row in answer["sub_headings"]] == [6], answer["sub_headings"]
    assert answer["sub_headings"][0]["text"].strip() == "nothing that parses", answer["sub_headings"]


def test_the_same_thread_reads_when_its_headings_carry_a_mark(tmp_path):
    """The other direction: a file whose headings carry dates is read, so the refusal above is about the
    headings and not about the reader."""
    root = thread_tree(tmp_path)
    answer = accepted(call("read_thread_source", {"root": str(root), "path": "thread-mixed.md"}))
    assert answer["rows"] and answer["rows"][0]["id"], answer["rows"]


def test_an_empty_reading_does_not_read_as_a_clean_answer(tmp_path):
    """A reading that answers every requirement with nothing is not a complete reading. ``items: []`` is
    the clean-empty answer this gate exists for: it must be refused, and it must name what it left out."""
    root = tree(tmp_path, {"req.md": REQUIREMENTS})
    brief = accepted(call("reader_brief", {"root": str(root), "kind": "restate",
                                           "requirements": str(root / "req.md")}))
    answer = call("record_reading", {"root": str(root), "requirements": str(root / "req.md"),
                                     "reading": {"nonce": brief["nonce"], "canary": "", "items": []}})
    reason = refused(answer, "ReadingRefused")
    assert "R1" in reason and "R2" in reason, reason


# ================================================================================ family 3: protocol refusals
#
# One test per tool whose refusal is a precondition of its work. Each asserts the *body* a caller reads:
# a refusal that arrives as a transport or execution error instead is a refusal the caller's own branch
# never sees, which is the difference between a proven gate and an asserted one.


def test_review_commits_refuses_over_the_protocol(tmp_path):
    """``review_commits`` reviews two commits of a repository; refs a repository cannot produce are
    refused, and the refusal is the answer rather than an execution error."""
    repo = git_repo(tmp_path / "repo")
    reason = refused(call("review_commits", {"repo": str(repo), "base_ref": "no-such-ref",
                                             "head_ref": "HEAD", "service": "pkg"}), "ReviewRefused")
    assert "no-such-ref" in reason or "git archive" in reason, reason


def test_gate_hook_refuses_an_unknown_baseline_over_the_protocol(tmp_path):
    """``gate_hook`` bakes the project's gate arguments into a hook script, which it can only do from a
    baseline the store holds."""
    repo = git_repo(tmp_path / "repo")
    reason = refused(call("gate_hook", {"store": str(repo / "golden.json"), "baseline": "no-such-baseline",
                                        "root": str(repo), "intent": "a change"}), "GateError")
    assert "no-such-baseline" in reason, reason


def test_override_block_refuses_where_no_block_stands(tmp_path):
    """``override_block`` overrides the standing merge-gate BLOCKs; with none standing there is nothing to
    override, and it says so instead of recording an override.

    This is the tool's first precondition. The test below is the rule behind it: a BLOCK that does stand,
    an override with no reason, and the same call with one -- refused, then recorded."""
    repo = git_repo(tmp_path / "repo")
    reason = refused(call("override_block", {"root": str(repo), "reason": "a change"}), "BlockRefused")
    assert "BLOCK" in reason, reason


def test_override_block_refuses_an_override_with_no_reason(tmp_path):
    """With a BLOCK standing, ``override_block`` still needs a reason: the empty one is refused by the
    tool's own rule rather than recorded, and the person's yes with a reason takes the BLOCK down."""
    root = blocked_tree(tmp_path)
    reason = refused(call("override_block", {"root": str(root), "reason": "   "}), "BlockRefused")
    assert "needs a reason" in reason, reason
    overridden = accepted(call("override_block", {"root": str(root), "reason": "accepted risk"},
                               person=the_person("yes")))
    assert overridden["status"] == "overridden", overridden
    assert overridden["override"]["record"] == "override", overridden


def test_record_disposition_refuses_outside_a_finding_store(tmp_path):
    """A ruling is keyed by a record the finding contract's store holds; with no store there is no record
    to rule on, so the log refuses rather than writing a line no report can read.

    This is the tool's first precondition. The test below is the rule behind it: a store that holds one
    finding, a ruling on a key it does not hold, and a ruling on the key it does."""
    root = tree(tmp_path)
    reason = refused(call("record_disposition", {"root": str(root), "fingerprint": "f" * 64,
                                                 "disposition": "fixed", "who": "a person", "round": "one",
                                                 "reason": "the guard was added"}), "DispositionRefused")
    assert "findings" in reason, reason
    assert not (root / ".deixon" / "findings" / "dispositions.jsonl").exists()


def test_record_disposition_refuses_a_fingerprint_the_store_does_not_hold(tmp_path):
    """``report_finding`` prints the fingerprint of the record it stores, and the ruling log refuses one the
    store does not hold: with a finding filed here, a ruling on another key is refused and nothing is
    written, while the key the store does hold takes the ruling."""
    root = contract_tree(tmp_path)
    filed = accepted(call("report_finding", finding_arguments(root)))
    ruling = {"root": str(root), "disposition": "fixed", "who": "Robin", "round": "two",
              "reason": "the lock now covers both statements"}
    reason = refused(call("record_disposition", {**ruling, "fingerprint": "0" * 64}), "DispositionRefused")
    assert "no recorded finding has fingerprint" in reason, reason
    assert not (root / ".deixon" / "findings" / "dispositions.jsonl").exists(), "a refused ruling was written"
    recorded = accepted(call("record_disposition", {**ruling, "fingerprint": filed["fingerprint"]}))
    assert recorded["status"] == "recorded", recorded
    assert recorded["effective"]["disposition"] == "fixed", recorded


def test_report_finding_refuses_a_bug_with_no_reproduction(tmp_path):
    """The contract's own sentence: a bug must cite a reproduction or a confirmation. The refusal names
    the alternative, so the caller can report a model-level finding instead."""
    root = tree(tmp_path)
    reason = refused(call("report_finding", {"root": str(root), "title": "a title", "status": "bug",
                                             "subject": "S", "property": "P",
                                             "catalogue": "data-consistency"}), "FindingRefused")
    assert "model-level finding" in reason, reason


def test_waive_property_refuses_with_no_active_specs(tmp_path):
    """A waiver waives one property of the active specs-R; with none there is nothing to waive.

    This is the tool's first precondition. The test below is the rule behind it: an active specs-R and the
    obligations it holds, a property outside them, and one inside them the person waives."""
    repo = git_repo(tmp_path / "repo")
    reason = refused(call("waive_property", {"root": str(repo), "property": "R1", "reason": "a change"}),
                     "WaiverRefused")
    assert "specs-R" in reason, reason


def test_waive_property_refuses_a_property_the_active_specs_do_not_hold(tmp_path):
    """With a specs-R active, a waiver names one of its @req obligations: a property it does not hold is
    refused with the ones it does, and an obligation it holds reaches the person, whose yes records it."""
    root = specs_r_tree(tmp_path)
    reason = refused(call("waive_property", {"root": str(root), "property": "NotAProperty",
                                             "reason": "counted elsewhere"}), "WaiverRefused")
    assert "unknown @req property" in reason, reason
    assert "NoOverdraft" in reason, f"the obligations the specs-R does hold are not named: {reason}"
    waived = accepted(call("waive_property", {"root": str(root), "property": "NoOverdraft",
                                              "reason": "counted elsewhere"}, person=the_person("yes")))
    assert waived["status"] == "waived", waived
    assert waived["waiver"]["property"] == "NoOverdraft", waived


# ================================================================== a value that names or orders nothing
#
# A path that does not exist is the input object every checker tool takes, and a tool that resolves it
# through the engine's path resolver refuses it by name with a ``{"refused": ...}`` body. Four of them
# handed the caller's string to the engine instead -- three paths and one ``view`` -- so the caller read
# a Python ``OSError`` (or git's own stderr) where every sibling gave it a refusal body, and a caller
# branching on the refusal shape could not see it. Each now resolves its input the way its siblings do.
# The control below is the same input object on a tool that always resolved it, so this is a comparison
# and not a complaint; ``test_a_repository_that_is_not_one_is_refused_by_the_engine`` pins the mechanism
# behind the repository case, which is the export step the review and the guard share.


def test_a_missing_model_path_is_refused_by_name(tmp_path):
    """The control: a model path that does not exist, on a tool that resolves it."""
    root = tree(tmp_path, {"req.md": REQUIREMENTS})
    answer = call("compare_readings", {"root": str(root), "model": str(root / "no-such-model.als"),
                                       "requirements": str(root / "req.md"), "readings": []})
    reason = refused(answer)
    assert "no-such-model.als" in reason, reason


@pytest.mark.parametrize("tool,arguments,sent", [
    ("assumption_check", {"assumed": "{missing}.tla", "published": "{missing}.tla", "constants": {}},
     "no-such-spec.tla"),
    ("pin_feature", {"root": "{root}", "feature": "one", "model": "{missing}.als",
                     "requirements": "{root}/req.md"}, "no-such-spec.als"),
    ("golden_review", {"repo": "{missing}-repo", "pkg": "pkg", "store": "{root}/golden.json"},
     "no-such-spec-repo"),
    ("golden_review", {"repo": "{missing}-repo", "pkg": "pkg", "store": "{root}/golden.json",
                       "decision": "accept"}, "no-such-spec-repo"),
    ("golden_run", {"repo": "{missing}-repo", "pkg": "pkg", "store": "{root}/golden.json", "base": "HEAD"},
     "no-such-spec-repo"),
    ("golden_approve", {"repo": "{missing}-repo", "pkg": "pkg", "store": "{root}/golden.json", "ref": "HEAD"},
     "no-such-spec-repo"),
    ("propose_slices", {"root": "{root}", "view": "bogus"}, "evidence, fix, or eval"),
], ids=["assumption_check", "pin_feature", "golden_review", "golden_review-accept", "golden_run",
        "golden_approve", "propose_slices"])
def test_a_value_that_resolves_to_nothing_is_refused_by_name(tmp_path, tool, arguments, sent):
    """The refusal each of the four must produce for the string it was given: the path that does not exist,
    or the three views it could have named, in the documented ``{"refused": ..., "reason": ...}`` body.

    ``propose_slices``' own ``view`` is "evidence/fix/eval": a fourth value is the same shape of input as a
    path no file answers to, and a refusal raised outside the funnel reaches the caller as an execution
    error just as a ``FileNotFoundError`` does. The ``golden_review`` case is sent twice -- once to present,
    once with ``decision="accept"`` -- because that tool resolves the repository on two paths (the presented
    read and the recording one), and a funnel on one of them leaves the other raising. ``golden_run`` and
    ``golden_approve`` are the two golden siblings that had no funnel at all: the export step's refusal
    reached their caller as ``{"error": "Error executing tool golden_run: git archive ..."}``."""
    root = tree(tmp_path, {"req.md": REQUIREMENTS})
    missing = str(root / "no-such-spec")
    filled = {key: (value.format(missing=missing, root=root) if isinstance(value, str) else value)
              for key, value in arguments.items()}
    answer = call(tool, filled)
    reason = refused(answer)
    assert sent in reason, f"{sent!r} is not named in {reason!r}"


def test_the_golden_tools_refuse_a_revision_the_repository_does_not_hold(tmp_path):
    """The same funnel, on the other fault the export step refuses: the repository exists and the revision
    does not, so git's own words are "not a valid object name". ``golden_run`` and ``golden_approve`` answer
    with the refusal body in one session, so the two tools that lacked the funnel are measured together."""
    repo = git_repo(tmp_path / "repo")
    store = tmp_path / "golden.json"
    run, approve = calls(
        ("golden_run", {"repo": str(repo), "pkg": "pkg", "store": str(store), "base": "no-such-ref"}),
        ("golden_approve", {"repo": str(repo), "pkg": "pkg", "store": str(store), "ref": "no-such-ref"}),
    )
    for answer in (run, approve):
        reason = refused(answer, "ReviewRefused")
        assert "git archive" in reason, reason
        assert "no-such-ref" in reason, reason


#: The accepted direction of the four-tool family, one case per tool: the *same* input object the refusal
#: test above sends, with the fault removed. ``arrange`` builds the fixture and returns the arguments;
#: ``engine_says`` states the answer the engine produced, which is what a resolver that refused valid input
#: could never reach.
def _says_implied(answer: dict) -> None:
    assert answer["implied"] is True, f"the comparison did not run: {answer}"
    assert answer["counterexample"] == [], answer


def _says_pinned(answer: dict) -> None:
    assert answer["feature"] == "loans", answer
    assert answer["pinned"]["model_sha"] and answer["pinned"]["requirements_sha"], answer


def _says_presented(answer: dict) -> None:
    assert answer["records"] == [] and answer["sheet"] == "", \
        f"the review did not present the tree it was given: {answer}"


def _says_proposed(answer: dict) -> None:
    assert "scored_proposals" in answer and "saved" in answer, \
        f"a view inside the three did not reach the proposals: {answer}"


def _pin_arguments(tmp_path: Path) -> dict:
    root = refine_pair(tmp_path)
    return {"root": str(root), "feature": "loans", "model": str(root / "library.als"),
            "requirements": str(root / "library.md")}


ACCEPTED = [
    ("assumption_check", spec_pair, _says_implied),
    ("pin_feature", _pin_arguments, _says_pinned),
    ("golden_review", lambda tmp: {"repo": str(git_repo(tmp / "repo")), "pkg": "pkg",
                                   "store": str(tmp / "golden.json")}, _says_presented),
    ("propose_slices", lambda tmp: {"root": str(tree(tmp)), "view": "evidence"}, _says_proposed),
]


@pytest.mark.parametrize("tool,arrange,engine_says", ACCEPTED,
                         ids=["assumption_check", "pin_feature", "golden_review", "propose_slices"])
def test_the_same_input_where_it_exists_reaches_the_engine(tmp_path, tool, arrange, engine_says):
    """The other direction of the same four tools: with the fault removed -- a ``.tla`` pair, a model and its
    requirements, a repository, the ``evidence`` view -- the call is not a refusal and the answer is the
    engine's own (``{"implied": true}``, the pinned pair, the presented sheet, the ranked proposals).

    Without this the refusal test above is satisfied by a resolver that refuses every path and by a view
    check that refuses every view: both are green over the spawned server, and both leave the tool unusable."""
    answer = accepted(call(tool, arrange(tmp_path)))
    engine_says(answer)


def test_a_repository_that_is_not_one_is_refused_by_the_engine(tmp_path):
    """The mechanism behind the ``golden_review`` cases above: the export step the review and the guard share
    refuses a path git cannot archive, in git's own words, so no caller of it meets a bare ``RuntimeError``;
    each of the four tools that show a caller the body maps the refusal (``review_commits``, ``golden_review``,
    ``golden_run`` and ``golden_approve``), and the two tests above send it through the protocol on
    ``golden_run`` and ``golden_approve`` as well as on ``golden_review``."""
    from deixon_engine.guard.jit import _export
    from deixon_engine.review.diff import ReviewRefused
    with pytest.raises(ReviewRefused, match="git archive"):
        _export(str(tmp_path / "no-such-repo"), "HEAD", tmp_path / "exported")


# ===================================================================================== break verification
#
# Fleet rule 12: the claim "mutating X fails test Y" carries the test name, the failing assert and the
# summary, and a test that replays the mutation so the claim cannot rot back into prose. Each row below
# deletes -- with one textual patch, in a *copy* -- the check the families above depend on: a refusal
# branch, the finding that makes an unparsable line visible, both ends of a documented bound, the funnel
# that turns a refusal into the body a caller reads over the protocol (``review_commits``, ``golden_review``,
# ``golden_run`` and ``golden_approve``), the resolver and the view check that keep a caller's unresolved
# string out of the engine, the export step that refuses a path git cannot archive, and the report gate's
# touched branch with its passing direction. Four of them are the other direction: a resolver that refuses
# every path, a review that refuses every repository and a view check that refuses every view, each of which
# passes the refusal tests and fails the accepted-direction control
# ``test_the_same_input_where_it_exists_reaches_the_engine``. ``test_every_row_bites`` drives them over the same fixtures the named tests use.
#
# How a row is measured:
#
# * the row's ``old`` text must occur **exactly once** in its module -- a patch that no longer matches is
#   a failed row, not a skip, because the claim is about this build;
# * the probe runs first against the shipped module and must pass, so a probe that fails on a healthy
#   build cannot stand in for a mutation;
# * the module's source is imported fresh under a unique name inside its own package (a copy, in a
#   temporary folder, never the worktree), so its relative imports resolve to the same objects the real
#   module uses;
# * the probe must then raise ``AssertionError`` -- the row's own named test, expressed as a probe, so
#   the red is the assertion and not an import-time accident.

_SERIAL = itertools.count()


def fixtures(base: Path) -> dict:
    """Every root the probes read, built once by the test that drives the rows."""
    tree_root = base / "probe-tree"
    tree_root.mkdir(parents=True, exist_ok=True)
    (tree_root / "app.py").write_text(SOURCE)
    (tree_root / "broken.py").write_text(BROKEN)
    (tree_root / "req.md").write_text(REQUIREMENTS)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tree_root), "a mutation probe makes one call and reads the answer")
    # the share rows store a policy when their mutation lets the value through, so they get a root of their
    # own: one row's accepted setting must not change the tree another row's probe reads
    share_root = base / "probe-share"
    share_root.mkdir(parents=True, exist_ok=True)
    (share_root / "app.py").write_text(SOURCE)
    note_stateless(str(share_root), "a mutation probe stores one setting and reads the answer")
    # the accepted direction of the four-tool family reads real files: one interface a comparison can run,
    # and a model with the requirements it carries, so the probe measures the engine's answer and not a
    # resolver's refusal
    specs = base / "probe-specs"
    specs.mkdir(parents=True, exist_ok=True)
    shutil.copy(COMPOSITION / "assumed" / "Billing_Iface.tla", specs / "Billing_Iface.tla")
    refine_root = base / "probe-refine"
    refine_root.mkdir(parents=True, exist_ok=True)
    for name in ("library.als", "library.md"):
        shutil.copy(REFINE / name, refine_root / name)
    note_stateless(str(refine_root), "a mutation probe pins one pair and reads the answer")
    return {"tree": tree_root, "share": share_root, "thread": THREAD_UNMARKED, "thread_mixed": THREAD_MIXED,
            "repo": git_repo(base / "probe-repo"), "spec": specs / "Billing_Iface.tla",
            "refine": refine_root}


def _share_answer(root: Path, value: float) -> dict:
    """``set_scan_policy``'s answer for one ``depth_fraction``, through the tool a caller calls."""
    from deixon_engine.mcp import server as SY
    tool = SY.build_server(prerequisite_problems=[])._tool_manager._tools["set_scan_policy"].fn
    return asyncio.run(tool(root=str(root), depth_fraction=value, ctx=None))


def _with_first_look(module, call_it):
    """Run ``call_it`` with the module's ``_first_look_value`` in force, then put the real one back."""
    from deixon_engine.survey import policy as real_policy
    saved = real_policy._first_look_value
    real_policy._first_look_value = module._first_look_value
    try:
        return call_it()
    finally:
        real_policy._first_look_value = saved


def probe_a_share_over_one_is_refused(module, roots: dict) -> None:
    """test_a_share_over_one_is_refused_by_its_bound: a share over 1 is refused and nothing is written."""
    answer = _with_first_look(module, lambda: _share_answer(roots["share"], 1e9))
    assert answer.get("refused"), f"a share of 1e9 was accepted: {answer}"


def probe_a_share_just_over_one_is_refused(module, roots: dict) -> None:
    """test_a_share_over_one_is_refused_by_its_bound: the boundary itself -- 1 + a little and 0 are refused."""
    over = _with_first_look(module, lambda: _share_answer(roots["share"], 1.0000001))
    zero = _with_first_look(module, lambda: _share_answer(roots["share"], 0))
    assert over.get("refused"), f"a share just over 1 was accepted: {over}"
    assert zero.get("refused"), f"a share of zero was accepted: {zero}"


def probe_a_reading_shape_is_refused(module, roots: dict) -> None:
    """test_a_reading_that_is_not_a_reading_is_refused: an object with no ``items`` is refused by shape."""
    from deixon_engine.errors import Refusal
    try:
        module.record_reading(str(roots["tree"]), str(roots["tree"] / "req.md"), {})
    except Refusal as exc:
        assert "items" in str(exc), f"refused for another reason: {exc}"
        return
    raise AssertionError("an object with no items was read as a reading")


def probe_an_unparsable_file_is_named(module, roots: dict) -> None:
    """test_an_unparsable_file_is_named_in_the_boundary_report: the boundary names the file it could not read."""
    from deixon_engine.index.python import build_index
    boundary = module.clone_boundary(build_index(str(roots["tree"])))
    assert any(entry.startswith("broken.py:") for entry in boundary.unparsed_files), \
        f"the unparsable file is not in the boundary: {boundary.unparsed_files}"


def probe_an_unreadable_heading_is_named_by_line(module, roots: dict) -> None:
    """test_a_thread_whose_headings_carry_nothing_is_refused_by_line: the refusal names the lines."""
    from deixon_engine.errors import Refusal
    try:
        module.thread_index(roots["thread"])
    except Refusal as exc:
        assert "lines 3, 6" in str(exc), f"the unreadable lines are not named: {exc}"
        return
    raise AssertionError("a file whose headings carry nothing read as one clean message")


def probe_a_page_past_the_last_is_refused(module, roots: dict) -> None:
    """test_a_page_past_the_last_is_refused_when_the_thread_is_chosen: the page bound is a refusal."""
    from deixon_engine.errors import Refusal
    try:
        answer = module.thread_index(roots["thread_mixed"], page=10 ** 9)
    except Refusal as exc:
        assert "page" in str(exc), f"refused by something other than the page bound: {exc}"
        return
    except IndexError as exc:
        raise AssertionError(f"a page past the last crashed instead of refusing: {exc}") from exc
    raise AssertionError(f"a page past the last was answered: {answer.get('page')}")


def probe_a_refusal_arrives_as_the_body(module, roots: dict) -> None:
    """test_review_commits_refuses_over_the_protocol: the refusal is the body the caller reads. Measured
    below the that_refuses floor (``_handler``): the funnel inside the handler is what the row patches, and
    the floor above it would answer the same refusal and let the row pass unmeasured."""
    from deixon_engine.errors import Refusal
    tool = _handler(module, "review_commits")
    try:
        answer = tool(repo=str(roots["repo"]), base_ref="no-such-ref", head_ref="HEAD", service="pkg")
    except Refusal as exc:
        raise AssertionError(f"the refusal left by the exception, so a caller reading the body sees no "
                             f"refusal: {exc}") from exc
    assert isinstance(answer, dict) and answer.get("refused"), f"no refusal body: {answer}"


def _handler(module, name: str):
    """A tool's handler below the that_refuses floor (wrapped on registration): the refusal each probe
    measures is the handler's own -- the resolvers' PathRefused wording, the view's own funnel -- where the
    floor above it answers every Refusal alike and would let a handler that stopped resolving, or stopped
    funnelling, pass on the floor's body. ``_needs_run``-gated tools refuse RunNotBegun there instead, so
    their roots carry a begun run (``note_stateless`` in ``fixtures``)."""
    return module.build_server(prerequisite_problems=[])._tool_manager._tools[name].fn.__wrapped__


def probe_a_missing_spec_path_is_refused(module, roots: dict) -> None:
    """test_a_value_that_resolves_to_nothing_is_refused_by_name[assumption_check]: a path that is not a file
    comes back as the refusal body naming it, never as the engine's own error."""
    tool = _handler(module, "assumption_check")
    missing = str(roots["tree"] / "no-such-spec")
    answer = tool(assumed=f"{missing}.tla", published=f"{missing}.tla", constants={})
    assert isinstance(answer, dict) and answer.get("refused"), f"no refusal body: {answer}"
    assert "no-such-spec" in str(answer.get("reason")), answer
    assert "not a path that exists" in str(answer.get("reason")), answer


def probe_a_missing_pin_model_is_refused(module, roots: dict) -> None:
    """test_a_value_that_resolves_to_nothing_is_refused_by_name[pin_feature]: same input, its own tool."""
    tool = _handler(module, "pin_feature")
    missing = str(roots["tree"] / "no-such-spec")
    answer = tool(root=str(roots["tree"]), feature="one", model=f"{missing}.als",
                  requirements=str(roots["tree"] / "req.md"))
    assert isinstance(answer, dict) and answer.get("refused"), f"no refusal body: {answer}"
    assert "no-such-spec" in str(answer.get("reason")), answer
    assert "not a path that exists" in str(answer.get("reason")), answer


def probe_a_view_outside_the_three_is_refused(module, roots: dict) -> None:
    """test_a_value_that_resolves_to_nothing_is_refused_by_name[propose_slices]: the view is refused by the
    three it could have named, in the body rather than by the exception."""
    from deixon_engine.errors import Refusal
    tool = _handler(module, "propose_slices")
    try:
        answer = tool(root=str(roots["tree"]), view="bogus")
    except Refusal as exc:
        raise AssertionError(f"the view refusal left by the exception, below the floor that would answer "
                             f"it: {exc}") from exc
    assert isinstance(answer, dict) and answer.get("refused"), f"no refusal body: {answer}"
    assert "evidence, fix, or eval" in str(answer.get("reason")), answer


def probe_a_real_assumption_reaches_the_engine(module, roots: dict) -> None:
    """test_the_same_input_where_it_exists_reaches_the_engine[assumption_check]: the same two paths, real,
    come back with the comparison's verdict -- a resolver that refused them cannot reach it."""
    tool = module.build_server(prerequisite_problems=[])._tool_manager._tools["assumption_check"].fn
    answer = tool(assumed=str(roots["spec"]), published=str(roots["spec"]),
                  constants={"OrderIds": "{o1, o2}"})
    assert isinstance(answer, dict) and "implied" in answer, f"a real .tla pair was refused: {answer}"
    assert answer["implied"] is True, answer


def probe_a_real_pin_reaches_the_engine(module, roots: dict) -> None:
    """test_the_same_input_where_it_exists_reaches_the_engine[pin_feature]: a model and its requirements that
    pass the done-gate are pinned, not refused by name."""
    tool = module.build_server(prerequisite_problems=[])._tool_manager._tools["pin_feature"].fn
    answer = tool(root=str(roots["refine"]), feature="loans", model=str(roots["refine"] / "library.als"),
                  requirements=str(roots["refine"] / "library.md"))
    assert isinstance(answer, dict) and "pinned" in answer, f"a real model pair was refused: {answer}"
    assert answer["feature"] == "loans", answer


def probe_a_real_repository_is_presented(module, roots: dict) -> None:
    """test_the_same_input_where_it_exists_reaches_the_engine[golden_review]: a repository git can archive is
    presented (an empty sheet, no records), not refused by the export step."""
    tool = module.build_server(prerequisite_problems=[])._tool_manager._tools["golden_review"].fn
    answer = asyncio.run(tool(repo=str(roots["repo"]), pkg="pkg", store=str(roots["repo"] / "golden.json"),
                              ctx=None))
    assert isinstance(answer, dict) and "records" in answer, f"a real repository was refused: {answer}"
    assert answer["records"] == [], answer


def probe_a_real_view_reaches_the_proposals(module, roots: dict) -> None:
    """test_the_same_input_where_it_exists_reaches_the_engine[propose_slices]: the documented ``evidence``
    view orders the proposals; a view check that refused every view lands here."""
    tool = module.build_server(prerequisite_problems=[])._tool_manager._tools["propose_slices"].fn
    answer = tool(root=str(roots["tree"]), view="evidence")
    assert isinstance(answer, dict) and "scored_proposals" in answer, f"a documented view was refused: {answer}"
    assert answer["saved"], answer


def probe_a_golden_run_refusal_arrives_as_the_body(module, roots: dict) -> None:
    """test_a_value_that_resolves_to_nothing_is_refused_by_name[golden_run]: the export step's refusal is the
    body a caller reads, not an exception that reaches it as an execution error."""
    from deixon_engine.errors import Refusal
    tool = _handler(module, "golden_run")
    try:
        answer = tool(repo=str(roots["tree"] / "no-such-repo"), pkg="pkg",
                      store=str(roots["tree"] / "golden.json"), base="HEAD")
    except Refusal as exc:
        raise AssertionError(f"the refusal left by the exception, so a caller reading the body sees no "
                             f"refusal: {exc}") from exc
    assert isinstance(answer, dict) and answer.get("refused"), f"no refusal body: {answer}"
    assert "git archive" in str(answer.get("reason")), answer


def probe_a_golden_approve_refusal_arrives_as_the_body(module, roots: dict) -> None:
    """test_a_value_that_resolves_to_nothing_is_refused_by_name[golden_approve]: the same funnel on the
    sibling that records the snapshot. Its body's ``run_dir`` is the load-bearing half: the in-handler
    funnel answers inside the run (``_refusal`` closes it there), where the floor above ``_needs_run``
    would answer the reason alone."""
    from deixon_engine.errors import Refusal
    tool = _handler(module, "golden_approve")
    try:
        answer = asyncio.run(tool(repo=str(roots["tree"] / "no-such-repo"), pkg="pkg",
                                  store=str(roots["tree"] / "golden.json"), ref="HEAD", ctx=None))
    except Refusal as exc:
        raise AssertionError(f"the refusal left by the exception, so a caller reading the body sees no "
                             f"refusal: {exc}") from exc
    assert isinstance(answer, dict) and answer.get("refused"), f"no refusal body: {answer}"
    assert "git archive" in str(answer.get("reason")), answer
    assert "run_dir" in answer, f"the refusal left the run without naming its dir: {answer}"


def probe_a_failed_export_is_refused(module, roots: dict) -> None:
    """test_a_repository_that_is_not_one_is_refused_by_the_engine: git's failure is a refusal, not a raise."""
    from deixon_engine.errors import Refusal
    try:
        module._export(str(roots["tree"] / "no-such-repo"), "HEAD", roots["tree"] / "exported")
    except Refusal as exc:
        assert "git archive" in str(exc), f"refused for another reason: {exc}"
        return
    raise AssertionError("a path git cannot archive was exported")


def probe_the_report_gate_wants_the_touched_list(module, roots: dict) -> None:
    """test_an_empty_report_does_not_pass_the_report_gate: a report that names nothing does not pass."""
    answer = module.check_report({}, {})
    assert answer["pass"] is False, f"an empty report passed the gate: {answer}"
    assert any("touched" in str(reason) for reason in answer["reasons"]), answer


def probe_a_complete_report_passes_the_gate(module, roots: dict) -> None:
    """test_a_complete_report_passes_the_report_gate: the review's own report, complete, passes."""
    answer = module.check_report({}, {"touched": []})
    assert answer["pass"] is True, f"a complete report was refused: {answer}"
    assert answer["reasons"] == [], answer


def probe_a_manifest_with_a_non_integer_sink_line_is_refused(module, roots: dict) -> None:
    """test_a_manifest_with_a_non_integer_sink_line_is_refused: a sink line of another type is refused."""
    root = roots["tree"] / "manifest-probe"
    root.mkdir(parents=True, exist_ok=True)
    module.Manifest.create(root, "well-formed", sink={"file": "Session.java", "line": 10},
                           **_manifest_pins())
    try:
        module.Manifest.create(root, "malformed", sink={"file": "Session.java", "line": "ten"},
                               **_manifest_pins())
    except module.ManifestError as refused:
        assert "sink needs a file and an integer line" in str(refused), str(refused)
        return
    raise AssertionError("a manifest with a non-integer sink line passed validate_pins")


@dataclass(frozen=True)
class Mutation:
    """One row: a textual patch over one module, and the probe that must fail under it."""

    name: str
    module: str        # the module under the patch, by dotted path
    old: str
    new: str
    test: str          # the named test the row breaks
    probe: Callable
    expect: tuple[str, ...] = ("AssertionError",)
    note: str = ""


SHARE_BOUND = ("    if k == \"depth_fraction\":\n"
               "        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= 1:\n"
               "            raise PolicyError(f\"{p}: {section}.{k} must be a number in (0, 1], got {v!r}\")\n"
               "        return float(v)\n")

READING_SHAPE = ("    if not isinstance(reading, dict) or not isinstance(reading.get(\"items\"), list):\n"
                 "        raise ReadingRefused(\"a reading is {nonce, canary, items: [...]}\")\n")

UNPARSED_FILES = ("    unparsed = sorted(f\"{s.file}:{s.line} ({s.note})\" for s in index.of(\"unparsed-file\"))\n")

UNMARKED_HEADINGS = ("            raise Refusal(f\"no message heading carries an id, address or date "
                     "(candidates at lines {listed})\")\n")

PAGE_BOUND = ("    if page < 1 or page > len(pages):\n"
              "        raise Refusal(f\"page: {page} outside the file's {len(pages)} page(s)\")\n")

REVIEW_FUNNEL = ("        from ..review.diff import review_git\n"
                 "        try:\n"
                 "            return review_git(repo, base_ref, head_ref, service=service, profile=profile, "
                 "subdir=subdir,\n"
                 "                              store=store, intent=intent_path, delta_spec=delta_spec)\n"
                 "        except Refusal as exc:\n"
                 "            return _refusal(exc)\n")

#: The bound's two ends, in one operator: widening it to (0, 2] or dropping either end must fail the test.
SHARE_END = "or not 0 < v <= 1:\n"

ASSUMPTION_RESOLVED = ("            assumed, _ = _paths(None, None, None, assumed, None)\n"
                       "            published, _ = _paths(None, None, None, published, None)\n")

PIN_FEATURE_RESOLVED = ("            model, _ = _paths(root, None, None, model, None, \".als\")\n"
                        "            requirements = resolve_spec_path(requirements, \".md\", root=root, "
                        "extra=[state_dir(root)])\n")

PROPOSE_VIEW_FUNNEL = ("        try:                          # a view outside the three is a refusal the "
                       "caller reads, not an error\n"
                       "            _check_view(view)\n"
                       "        except Refusal as exc:\n"
                       "            return _refusal(exc)\n")

EXPORT_REFUSAL = ("        from ..review.diff import ReviewRefused\n"
                  "        raise ReviewRefused(f\"git archive {ref} in {repo!r}: {arc.stderr.decode()[:200]}\")\n")

#: The export's guard: the mutation removes it, so every repository is refused and a real one never reaches
#: the guard that reads it.
EXPORT_GUARD = "    if arc.returncode != 0:\n"

#: ``golden_review``'s presenting read: the mutation refuses every repository, the one that exists included, so
#: the tool is never seen presenting a tree it can export.
GOLDEN_REVIEW_PRESENTS = ("            sheet, records = _review(repo, ref, pkg, Path(store), props, decision, "
                          "alloy,\n"
                          "                                     accept_decided_by=decided)\n")

#: The funnels ``golden_run`` and ``golden_approve`` gained: the mutation removes one, so the export step's
#: refusal leaves by the exception and the caller reads an execution error instead of the body.
GOLDEN_RUN_FUNNEL = ("        try:\n"
                     "            code, report, stats = _run(repo, base, head, pkg, Path(store), gate=gate)\n"
                     "        except Refusal as exc:                 # a repository or revision git cannot "
                     "export: the refusal\n"
                     "            return _refusal(exc)\n")

GOLDEN_APPROVE_FUNNEL = ("        except Refusal as exc:\n"
                         "            # Here, not for the floor: ``_refusal`` closes the call's run, and the run "
                         "dir it names belongs\n"
                         "            # in this body. The tool's floor (``that_refuses``) sits *outside* "
                         "``_needs_run``, which has\n"
                         "            # already closed the run and reset the binding by the time an exception "
                         "reaches it -- so the\n"
                         "            # floor's ``_refusal`` finds no run to close and answers the reason alone, "
                         "dropping the\n"
                         "            # ``run_dir``/``run_dir_kept`` a store or a pointer nothing can read must "
                         "still name.\n"
                         "            return _refusal(exc)\n"
                         "        return {\"slices\": len(d[\"slices\"]), \"ref\": d[\"ref\"], \"derivation\": d.get(\"derivation\"),\n")

#: The branch and its body together: patching the condition alone leaves the ``elif`` indexing a key the
#: mutation says may be absent, which measures a ``KeyError`` instead of the gate.
REPORT_TOUCHED = ("    if \"touched\" not in report:\n"
                  "        reasons.append(\"the report names no touched proposals: list every introduced or "
                  "touched \"\n"
                  "                       \"one by id, introduced first\")\n")

REPORT_PASS = "    return {\"pass\": not reasons, \"reasons\": reasons}\n"

#: The manifest contract's sink-line type check: removing it lets a manifest whose ``line`` is not an integer
#: pass ``validate_pins`` and be saved as a valid manifest.
SINK_LINE_CHECK = ("        if not isinstance(sink.get(\"line\"), int) or not sink.get(\"file\"):\n")

MUTATIONS: list[Mutation] = [
    Mutation(
        name="share-bound-dropped",
        module="deixon_engine.survey.policy",
        old=SHARE_BOUND,
        new=("    if k == \"depth_fraction\":\n"
             "        return float(v)   # mutation: any number is a share, so one over 1 is stored as a budget\n"),
        test="test_a_share_over_one_is_refused_by_its_bound",
        probe=probe_a_share_over_one_is_refused,
        note="a quota computed from a share over 1 models the whole population and calls it a sample",
    ),
    Mutation(
        name="share-bound-widened",
        module="deixon_engine.survey.policy",
        old=SHARE_END,
        new="or not 0 < v <= 2:   # mutation: a share of 1 + a little is taken as a share of the whole\n",
        test="test_a_share_over_one_is_refused_by_its_bound",
        probe=probe_a_share_just_over_one_is_refused,
        note="the documented bound is (0, 1]; widening it admits a share of more than the population",
    ),
    Mutation(
        name="reading-shape-dropped",
        module="deixon_engine.refine.readings",
        old=READING_SHAPE,
        new=("    if False:   # mutation: any object is read as a reading, so one carrying nothing is taken\n"
             "        raise ReadingRefused(\"a reading is {nonce, canary, items: [...]}\")\n"),
        test="test_a_reading_that_is_not_a_reading_is_refused",
        probe=probe_a_reading_shape_is_refused,
        note="the refusal moves on to the nonce, so the caller is told the wrong thing about its own answer",
    ),
    Mutation(
        name="unparsable-file-dropped",
        module="deixon_engine.survey.census",
        old=UNPARSED_FILES,
        new="    unparsed = []   # mutation: a file the index could not read leaves the boundary report\n",
        test="test_an_unparsable_file_is_named_in_the_boundary_report",
        probe=probe_an_unparsable_file_is_named,
        note="the denominator then counts a file it never read as read: a smaller world reported as the whole",
    ),
    Mutation(
        name="unreadable-heading-lines-dropped",
        module="deixon_engine.integrations.thread",
        old=UNMARKED_HEADINGS,
        new="            pass   # mutation: a file whose headings carry nothing reads as one clean message\n",
        test="test_a_thread_whose_headings_carry_nothing_is_refused_by_line",
        probe=probe_an_unreadable_heading_is_named_by_line,
        note="the file becomes one synthetic message, so the lines it could not read are never quoted",
    ),
    Mutation(
        name="page-bound-dropped",
        module="deixon_engine.integrations.thread",
        old=PAGE_BOUND,
        new=("    if False:   # mutation: a page that does not exist reads as whatever the index lands on\n"
             "        raise Refusal(f\"page: {page} outside the file's {len(pages)} page(s)\")\n"),
        test="test_a_page_past_the_last_is_refused_when_the_thread_is_chosen",
        probe=probe_a_page_past_the_last_is_refused,
        note="a page number past the end indexes off the list instead of being refused by the count",
    ),
    Mutation(
        name="refusal-leaves-by-the-exception",
        module="deixon_engine.mcp.server",
        old=REVIEW_FUNNEL,
        new=("        from ..review.diff import review_git\n"
             "        return review_git(repo, base_ref, head_ref, service=service, profile=profile, "
             "subdir=subdir,\n"
             "                              store=store, intent=intent_path, delta_spec=delta_spec)\n"
             "        # mutation: the refusal leaves by the exception, not the body the caller reads\n"),
        test="test_review_commits_refuses_over_the_protocol",
        probe=probe_a_refusal_arrives_as_the_body,
        note="a caller branching on {\"refused\": ...} then meets an execution error on the hop it takes",
    ),
    Mutation(
        name="assumption-path-unresolved",
        module="deixon_engine.mcp.server",
        old=ASSUMPTION_RESOLVED,
        new=("            assumed = assumed   # mutation: the caller's strings reach the engine unresolved\n"
             "            published = published\n"),
        test="test_a_value_that_resolves_to_nothing_is_refused_by_name[assumption_check]",
        probe=probe_a_missing_spec_path_is_refused,
        expect=("FileNotFoundError",),
        note="the caller reads [Errno 2] No such file or directory instead of the refusal naming the path",
    ),
    Mutation(
        name="pin-feature-path-unresolved",
        module="deixon_engine.mcp.server",
        old=PIN_FEATURE_RESOLVED,
        new=("            model = model   # mutation: the model path reaches the analyser as it was typed\n"
             "            requirements = requirements\n"),
        test="test_a_value_that_resolves_to_nothing_is_refused_by_name[pin_feature]",
        probe=probe_a_missing_pin_model_is_refused,
        expect=("FileNotFoundError",),
        note="the same unvalidated path, on the tool that pins a feature's files",
    ),
    Mutation(
        name="propose-slices-view-unfunnelled",
        module="deixon_engine.mcp.server",
        old=PROPOSE_VIEW_FUNNEL,
        new="        _check_view(view)   # mutation: the refusal is raised outside the funnel again\n",
        test="test_a_value_that_resolves_to_nothing_is_refused_by_name[propose_slices]",
        probe=probe_a_view_outside_the_three_is_refused,
        note="_check_view's refusal leaves by the exception below the floor: the handler's own funnel is "
             "gone (the floor would still answer it, without the view named in the body)",
    ),
    Mutation(
        name="assumption-always-refused",
        module="deixon_engine.mcp.server",
        old=ASSUMPTION_RESOLVED,
        new=("            raise Refusal(f\"no .tla file {assumed}: not a path that exists\")   "
             "# mutation: every path is refused, the real one too\n"),
        test="test_the_same_input_where_it_exists_reaches_the_engine[assumption_check]",
        probe=probe_a_real_assumption_reaches_the_engine,
        note="the refusal test stays green: a resolver that refuses every path refuses the missing one too",
    ),
    Mutation(
        name="pin-always-refused",
        module="deixon_engine.mcp.server",
        old=PIN_FEATURE_RESOLVED,
        new=("            raise Refusal(f\"no .als file {model}: not a path that exists\")   "
             "# mutation: every path is refused, the real one too\n"),
        test="test_the_same_input_where_it_exists_reaches_the_engine[pin_feature]",
        probe=probe_a_real_pin_reaches_the_engine,
        note="a pin tool that refuses every model pair reads exactly like one that validates its input",
    ),
    Mutation(
        name="golden-review-always-refused",
        module="deixon_engine.mcp.server",
        old=GOLDEN_REVIEW_PRESENTS,
        new=("            raise Refusal(f\"no repository at {repo}\")   "
             "# mutation: every repository is refused, the real one too\n"),
        test="test_the_same_input_where_it_exists_reaches_the_engine[golden_review]",
        probe=probe_a_real_repository_is_presented,
        note="the refusal case stays green: a review that refuses every repository refuses the missing one",
    ),
    Mutation(
        name="propose-slices-view-always-refused",
        module="deixon_engine.mcp.server",
        old=PROPOSE_VIEW_FUNNEL,
        new=("        if True:   # mutation: every view is refused, the three the tool documents included\n"
             "            return _refusal(Refusal(f\"unknown view {view!r}: evidence, fix, or eval\"))\n"),
        test="test_the_same_input_where_it_exists_reaches_the_engine[propose_slices]",
        probe=probe_a_real_view_reaches_the_proposals,
        note="a view check that refuses every view passes the refusal test and ranks nothing",
    ),
    Mutation(
        name="export-failure-raised",
        module="deixon_engine.guard.jit",
        old=EXPORT_REFUSAL,
        new=("        raise RuntimeError(f\"git archive {ref}: {arc.stderr.decode()[:200]}\")   "
             "# mutation: no handler maps it\n"),
        test="test_a_repository_that_is_not_one_is_refused_by_the_engine",
        probe=probe_a_failed_export_is_refused,
        expect=("RuntimeError",),
        note="golden_review and its siblings then show the caller a Python error where the siblings refuse",
    ),
    Mutation(
        name="golden-run-unfunnelled",
        module="deixon_engine.mcp.server",
        old=GOLDEN_RUN_FUNNEL,
        new=("        code, report, stats = _run(repo, base, head, pkg, Path(store), gate=gate)\n"
             "        # mutation: the export step's refusal leaves by the exception, not the body the caller reads\n"),
        test="test_a_value_that_resolves_to_nothing_is_refused_by_name[golden_run]",
        probe=probe_a_golden_run_refusal_arrives_as_the_body,
        note="the guard answers \"Error executing tool golden_run: git archive ...\" where its sibling refuses",
    ),
    Mutation(
        name="golden-approve-unfunnelled",
        module="deixon_engine.mcp.server",
        old=GOLDEN_APPROVE_FUNNEL,
        new=("        pass   # mutation: the export step's refusal leaves by the exception, not the body\n"
             "        return {\"slices\": len(d[\"slices\"]), \"ref\": d[\"ref\"], \"derivation\": d.get(\"derivation\"),\n"),
        test="test_a_value_that_resolves_to_nothing_is_refused_by_name[golden_approve]",
        probe=probe_a_golden_approve_refusal_arrives_as_the_body,
        note="the same fifth tool of the defect: the snapshot step's refusal reaches the caller unmapped",
    ),
    Mutation(
        name="report-touched-dropped",
        module="deixon_engine.review.report",
        old=REPORT_TOUCHED,
        new=("    if True:   # mutation: a report that names no touched proposals passes this branch\n"
             "        pass\n"),
        test="test_an_empty_report_does_not_pass_the_report_gate",
        probe=probe_the_report_gate_wants_the_touched_list,
        note="a report that names nothing passes the gate: the check is counted and never fires",
    ),
    Mutation(
        name="report-gate-never-passes",
        module="deixon_engine.review.report",
        old=REPORT_PASS,
        new=("    return {\"pass\": False, \"reasons\": reasons or [\"mutation: a complete report is refused\"]}\n"),
        test="test_a_complete_report_passes_the_report_gate",
        probe=probe_a_complete_report_passes_the_gate,
        note="the gate that cannot open is as blind as one that cannot close: the control's whole point",
    ),
    Mutation(
        name="manifest-type-check-removed",
        module="deixon_engine.security.manifest",
        old=SINK_LINE_CHECK,
        new="        if False:   # mutation: a sink line of another type passes the manifest check\n",
        test="test_a_manifest_with_a_non_integer_sink_line_is_refused",
        probe=probe_a_manifest_with_a_non_integer_sink_line_is_refused,
        note="a manifest whose sink line is not an integer passes the contract check and is saved as valid",
    ),
]


def source_of(module: str) -> str:
    """The live source of the module a row patches."""
    return Path(importlib.import_module(module).__file__).read_text(encoding="utf-8")


def load(module: str, source: str, workspace: Path):
    """Import ``source`` as a sibling of ``module`` under a unique name, from a copy in ``workspace``."""
    package = module.rpartition(".")[0]
    unique = f"{package}._mutant_{module.rpartition('.')[2]}_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    copy = importlib.util.module_from_spec(spec)
    sys.modules[unique] = copy
    try:
        spec.loader.exec_module(copy)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return copy


def unload(module) -> None:
    sys.modules.pop(getattr(module, "__name__", ""), None)


@dataclass
class Verdict:
    """What one row measured."""

    row: Mutation
    bit: bool
    detail: str = ""


def _raised(probe, module, roots) -> BaseException | None:
    try:
        probe(module, roots)
    except BaseException as raised:            # noqa: BLE001 - the exception *is* the measurement
        return raised
    return None


def measure(row: Mutation, workspace: Path, roots: dict) -> Verdict:
    """One row, both directions: the probe passes on the shipped source and fails on the patched copy."""
    source = source_of(row.module)
    matches = source.count(row.old)
    if matches != 1:
        return Verdict(row, False, f"the patch matches {row.module}'s source {matches} times, not once")
    healthy = importlib.import_module(row.module)
    raised = _raised(row.probe, healthy, roots)
    if raised is not None:
        return Verdict(row, False, f"the probe does not pass on the shipped module: "
                                   f"{type(raised).__name__}: {raised}")
    copy = load(row.module, source.replace(row.old, row.new), workspace)
    try:
        raised = _raised(row.probe, copy, roots)
    finally:
        unload(copy)
    if raised is None:
        return Verdict(row, False, "the probe still passes under the mutation, so the row is not a gate")
    if type(raised).__name__ not in row.expect:
        return Verdict(row, False, f"the probe failed with {type(raised).__name__}, which the row does not "
                                   f"claim ({'/'.join(row.expect)}): {raised}")
    return Verdict(row, True, f"{type(raised).__name__}: {raised}")


def measure_all(rows, workspace: Path, roots: dict) -> list[Verdict]:
    workspace.mkdir(parents=True, exist_ok=True)
    return [measure(row, workspace, roots) for row in rows]


def render(verdicts, only_unmeasured: bool = False) -> str:
    """The table, rendered from the rows: the prose and the gate cannot part company."""
    out = []
    for number, verdict in enumerate(verdicts, start=1):
        if only_unmeasured and verdict.bit:
            continue
        row = verdict.row
        out.append(f"{number}. {row.name} -- {'bites' if verdict.bit else 'DOES NOT BITE'}: "
                   f"{verdict.detail or 'no detail'}")
        out.append(f"    {row.module}: {row.old.strip().splitlines()[0]} -> "
                   f"{row.new.strip().splitlines()[0]}")
        out.append(f"    breaks {row.test}")
        if row.note:
            out.append(f"    note: {row.note}")
    return "\n".join(out) or "every row bit"


def test_every_row_bites(tmp_path):
    """Each row deletes one check and its named test fails; the table above is this test's output."""
    verdicts = measure_all(MUTATIONS, tmp_path / "measure", fixtures(tmp_path))
    assert [verdict.row.name for verdict in verdicts] == [
        "share-bound-dropped", "share-bound-widened", "reading-shape-dropped", "unparsable-file-dropped",
        "unreadable-heading-lines-dropped", "page-bound-dropped", "refusal-leaves-by-the-exception",
        "assumption-path-unresolved", "pin-feature-path-unresolved", "propose-slices-view-unfunnelled",
        "assumption-always-refused", "pin-always-refused", "golden-review-always-refused",
        "propose-slices-view-always-refused", "export-failure-raised", "golden-run-unfunnelled",
        "golden-approve-unfunnelled", "report-touched-dropped", "report-gate-never-passes",
        "manifest-type-check-removed"]
    assert all(verdict.bit for verdict in verdicts), render(verdicts, only_unmeasured=True)
