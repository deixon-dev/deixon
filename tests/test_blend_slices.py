"""The blend slice: the instruction boundary, its anchors, the join, the census and the model.

Every fixture here is constructed (this repository's own names, no third party's text): ``guarded`` is a tree
whose guard is in it and is the census's positive control, ``unguarded`` is the same tree with the guard removed,
``prose-only`` states no obligation a reader can anchor, ``code-only`` has no instruction half at all,
``declaration-only`` declares an effect no code consumes, and ``python`` exercises the :mod:`ast` reader.

What these tests hold, in the design's terms: an anchor is quoted and never paraphrased; a subject is looked up
by exact name and never guessed; an absence row is admitted only with a control that was found **in the same
run**; and nothing here reports that an instruction set and a codebase correspond or fail to correspond.
"""

from __future__ import annotations

import asyncio
import json
import textwrap

import pytest

from deixon_engine.blend import REFUSAL_CODES, BlendRefused
from deixon_engine.blend import model as M
from deixon_engine.blend.anchors import modality_at, modality_of, read_anchors, subjects_of
from deixon_engine.blend.boundary import discover, instruction_files, language_of, production_files
from deixon_engine.blend.census import run_census
from deixon_engine.blend.code import reader_for
from deixon_engine.blend.errors import Refused
from deixon_engine.blend.join import MAX_SUBJECT_SITES, join, novelty, read_subject, score
from deixon_engine.blend.composition import blend_percentage, measure_composition, report_line
from deixon_engine.blend.report import instruction_slices, summary
from deixon_engine.mcp import server as SERVER_MODULE
from deixon_engine.refine.begin import note_stateless
from blend_mutations import MUTATIONS, below_threshold_tree, composition_trees, fixtures, measure_all, render

FIXTURES = "tests/fixtures/blend"


def _root(name: str):
    from pathlib import Path
    return Path(FIXTURES) / name


def _tree(tmp_path, files: dict[str, str]):
    root = tmp_path / "t"
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
    return root


# ---------------------------------------------------------------------------------------------------- anchors


def test_the_strongest_wording_wins_and_must_not_never_degrades_into_must():
    assert modality_of("The writer must not run twice") == ("must not", 1.0)
    assert modality_of("it must run") == ("must", 0.8)
    assert modality_at("Always before the send")[0] == "always"       # the earlier lexeme wins


def test_a_description_is_not_an_obligation_and_an_unrecognised_modality_is_refused():
    """"the only writer" is a description; "should" is a modality the lexicon refuses instead of anchoring."""
    anchors = read_anchors(instruction_files(_root("guarded")))
    assert not any("only writer" in a.quote for a in anchors.anchors)
    prose = read_anchors(instruction_files(_root("prose-only")))
    assert prose.anchors == []
    assert {r.reason for r in prose.refusals} == {"unanchored-prose"}
    assert any("prefer" in r.missing for r in prose.refusals)


def test_a_quote_is_the_sentence_that_carries_the_modal_word_and_its_heading_scope():
    anchors = read_anchors(instruction_files(_root("guarded")))
    archive = next(a for a in anchors.anchors if a.subject == "archive")
    assert archive.quote == ("- `archive` must be an absolute path before `rotate` copies the journal.")
    assert archive.file == "AGENTS.md" and archive.line == 16
    assert archive.heading == "Ledger.rotate(name)"
    assert archive.modality == "must" and archive.severity == 0.8


def test_prose_beside_a_bullet_list_is_its_own_sentence_not_the_bullet_s_subject():
    """A prose line at column 0 ends the list: the obligation is never read under the bullet above it."""
    anchors, _ = _units(textwrap.dedent("""\
        ### Thing(option)

        - `callback` {Function} A listener.

        One and only one of `port`, `server` or `noServer` must be provided or an error is thrown.
        """))
    listed = next(a for a in anchors if "One and only one" in a.quote)
    assert listed.subjects == ("port", "server", "noServer")


def test_a_pronoun_takes_the_paragraph_s_declaration_and_nothing_else():
    """A prose sentence that opens with a bare pronoun takes the paragraph's own term; with none, it is unanchored."""
    anchors, _ = _units(textwrap.dedent("""\
        ### Server

        `WebSocket` is the class of the connection. It must be called before the handshake.
        """))
    assert anchors[0].subjects == ("WebSocket",) and anchors[0].subject_source == "paragraph-declaration"
    loose, loose_refusals = _units("### Server\n\nIt must be called before the handshake.\n")
    assert loose == [] and {r.reason for r in loose_refusals} == {"unanchored-prose"}


def _units(markdown: str):
    from deixon_engine.blend.boundary import InstructionFile
    return read_anchors([InstructionFile("AGENTS.md", "agents", markdown)]).anchors, \
        read_anchors([InstructionFile("AGENTS.md", "agents", markdown)]).refusals


def test_the_identifiers_after_the_modal_word_are_not_subjects_of_the_obligation():
    subjects, _ = subjects_of("`root` must be provided, or `Ledger` throws when it is constructed.",
                              "`root` must".index("must"))
    assert subjects == ("root",)


# --------------------------------------------------------------------------------------------------- boundary


def test_the_boundary_is_the_manifest_s_registry_and_the_instruction_files_kinds_are_printed():
    boundary = discover(_root("guarded"))
    assert boundary.language == "node"
    assert [(f.rel, f.kind) for f in boundary.instruction_files] == [("AGENTS.md", "agents")]
    kinds = {(e.name, e.kind) for e in boundary.entries}
    assert ("ledger-tools", "manifest-main") in kinds
    # the registry export resolves to the file that *declares* the exported class, not the entry file
    assert [e for e in boundary.entries if e.kind == "registry-export"][0].rel == "lib/ledger.js"
    assert sorted(boundary.production_files) == ["index.js", "lib/ledger.js"]


def test_a_documented_api_page_is_an_api_contract_and_test_files_are_counted_not_read(tmp_path):
    tree = _tree(tmp_path, {
        "package.json": '{"name": "t", "main": "index.js"}',
        "index.js": "module.exports = require('./lib/x');\n",
        "lib/x.js": "module.exports = () => 1;\n",
        "doc/x.md": "### X(options)\n\n- `size` must be a number.\n",
        "test/x.test.js": "require('../lib/x')();\n",
    })
    boundary = discover(tree)
    assert [(f.rel, f.kind) for f in boundary.instruction_files] == [("doc/x.md", "api-contract")]
    assert boundary.production_files == ["index.js", "lib/x.js"]
    assert boundary.skipped_code_files == 1        # the test file is counted, never read as production code


def test_code_without_an_instruction_half_is_refused_not_sliced():
    with pytest.raises(BlendRefused) as exc:
        instruction_slices(_root("code-only"))
    assert "no instruction file" in str(exc.value)


@pytest.mark.parametrize(("name", "source_file"), [
    ("java-degraded", "Writer.java"),
    ("go-degraded", "writer.go"),
])
def test_java_and_go_trees_are_refused_at_the_boundary_not_read_as_python(name, source_file):
    """C-BLEND-1 scopes Node and Python; positive Java/Go joins are out of scope for this cut.

    A Java/Go tree is discovered as its own language with its source file counted as production, but it has
    no manifest entry this cut reads, so the boundary refuses it as "no entry point" and the slice entry
    point raises ``BlendRefused``. The source file is counted, never AST-read as Python and never positively
    joined.
    """
    language = name.split("-")[0]
    tree = _root(name)
    assert language_of(tree) == language
    boundary = discover(tree)
    assert boundary.language == language
    assert boundary.entries == []
    assert boundary.production_files == [source_file]
    assert boundary.unparsed == []
    assert boundary.qualifies() == (False,
                                    "no entry point the instructions can name: a declaration with no implementation")
    with pytest.raises(BlendRefused) as exc:
        instruction_slices(tree)
    assert "no entry point the instructions can name" in str(exc.value)
    comp = measure_composition(tree)
    assert comp["verdict"] == "REFUSED" and comp["refusal"] == "no-code-half"
    assert "scope note" in comp["scope_note"] and "never a verdict" in comp["scope_note"]


def test_the_declaration_only_fixture_is_a_scope_note_not_a_finding():
    """The declaration-only fixture declares an effect no code consumes: its boundary and anchor are
    asserted, and the slice refuses it as ``declaration-only`` rather than reporting an absence. The
    fixture is exactly what its name says, not vestigial."""
    boundary = discover(_root("declaration-only"))
    assert boundary.language == "node"
    assert [(f.rel, f.kind) for f in boundary.instruction_files] == [("SKILL.md", "skill")]
    kinds = {(e.name, e.kind, e.rel) for e in boundary.entries}
    assert ("journal-tools", "manifest-main", "index.js") in kinds
    assert ("journal-tools", "registry-export", "lib/journal.js") in kinds
    anchors = read_anchors(boundary.instruction_files)
    assert len(anchors.anchors) == 1
    anchor = anchors.anchors[0]
    assert anchor.subjects == ("journal",) and anchor.declares_cardinality is True
    assert anchor.quote == "- `journal` must be written exactly once per append."
    assert anchor.file == "SKILL.md" and anchor.line == 10
    record = instruction_slices(_root("declaration-only"), check_model=False)
    assert record["rows"] == [] and record["findings"] == []
    assert "declaration-only" in {r["refused"] for r in record["refusals"]}


# ------------------------------------------------------------------------------------------------------- join


def test_a_guarded_tree_keeps_every_obligation_and_each_kept_row_is_a_control():
    record = instruction_slices(_root("guarded"), control_root=_root("guarded"), check_model=False)
    assert [r["verdict"] for r in record["rows"]] == ["ENFORCED", "ENFORCED", "ENFORCED"]
    assert record["findings"] == []
    assert record["controls"]["enforced_rows"] == 3
    assert record["model"] is None                       # nothing to model: no absence row


def test_an_unguarded_tree_names_the_site_the_obligation_is_broken_at_with_its_controls():
    record = instruction_slices(_root("unguarded"), control_root=_root("guarded"), check_model=False)
    finding = next(r for r in record["rows"] if r["verdict"] == "ABSENT")
    assert finding["anchor"]["quote"].startswith("- `archive` must be an absolute path")
    site = finding["subjects"][0]["unguarded"][0]
    assert site["at"] == "lib/ledger.js:24" and "copyFileSync" in site["text"]
    assert finding["c"] == 1.0 and finding["priority"] == 93 and finding["eligible"] is True
    assert record["findings"] == [finding["row"]]
    assert record["controls"]["enforced_rows"] >= 1      # the same-run control the absence is admitted against


def test_a_guard_in_the_constructor_covers_the_option_every_method_reads():
    boundary = discover(_root("guarded"))
    reading = read_subject("root", reader_for(boundary), "lib/ledger.js")
    assert reading.verdict == "ENFORCED" and reading.consumes and not reading.unguarded


def test_a_name_coincidence_is_not_a_read_of_the_option(tmp_path):
    """Only a read off ``this``/``options``/``config`` is the anchored option, never a helper's local of the same
    name: with no option read at all the row is refused for want of a code path, instead of an absence invented
    from a name coincidence."""
    tree = _tree(tmp_path, {
        "package.json": '{"name": "t", "main": "index.js"}',
        "index.js": "module.exports = require('./lib/ledger');\n",
        "lib/ledger.js": ("class Ledger {\n"
                          "  constructor(options) {\n"
                          "    this.options = options;\n"
                          "  }\n"
                          "}\n"
                          "function verifyPath(root) {\n"
                          "  return check(root);\n"
                          "}\n"
                          "module.exports = Ledger;\n"),
        "AGENTS.md": "### Ledger(options)\n\n- `root` must be provided, or `Ledger` throws when constructed.\n",
    })
    boundary = discover(tree)
    reading = read_subject("root", reader_for(boundary), "lib/ledger.js")
    assert reading.verdict == "NO-PATH" and not reading.consumes
    assert [f"{s.file}:{s.line}" for s in reading.not_in_scope] == ["lib/ledger.js:7"]
    record = instruction_slices(tree, control_root=_root("guarded"), check_model=False)
    assert record["rows"] == [] and record["findings"] == []
    assert "no-both-halves-mismatch" in {r["refused"] for r in record["refusals"]}


def test_a_subject_used_outside_the_anchored_entry_is_a_one_half_row_not_a_finding(tmp_path):
    tree = _tree(tmp_path, {
        "package.json": '{"name": "t", "main": "index.js"}',
        "index.js": "module.exports = require('./lib/other');\n",
        "lib/other.js": "function other(options) { return make(options.size); }\nmodule.exports = other;\n",
        "lib/main.js": "class Thing { constructor(o) { this.o = o; } }\nmodule.exports = Thing;\n",
        "lib/make.js": "function make(n) { return n; }\nmodule.exports = make;\n",
        "AGENTS.md": "### Thing(options)\n\n- `size` must be a number.\n",
    })
    boundary = discover(tree)
    rows, refusals = join(read_anchors(boundary.instruction_files).anchors, boundary, reader_for(boundary))
    assert rows == []
    assert [r.reason for r in refusals] == ["no-both-halves-mismatch"]


def test_a_duty_on_the_reader_is_refused_rather_than_reported_as_an_absence():
    record = instruction_slices(_root("guarded"), control_root=_root("guarded"), check_model=False,
                               code_only_spans=[("lib/ledger.js", 22)])
    reasons = {r["refused"] for r in record["refusals"]}
    assert "unanchored-prose" in reasons and "ambiguous-or-unresolved-subject" in reasons
    assert "declaration-only" in {r["refused"] for r in instruction_slices(
        _root("declaration-only"), check_model=False)["refusals"]}


def test_priority_is_the_design_s_formula_and_the_threshold_excludes_only_its_stated_class():
    assert score(0.6, 0.7, 0.6, 0.0) == 53           # the class 60 excludes
    assert score(0.8, 0.7, 0.6, 0.0) == 60           # the weakest class it admits
    assert score(0.8, 1.0, 1.0, 1.0) == 93


def test_a_below_threshold_row_is_not_speced_even_with_a_control_gap(tmp_path):
    """A candidate below the 60 priority threshold stays out of the speced set even when R>=0.7 and C>0:
    the threshold, not the reach or the control gap, is the gate that refuses it."""
    boundary = discover(below_threshold_tree(tmp_path))
    rows, refusals = join(read_anchors(boundary.instruction_files).anchors, boundary,
                          reader_for(boundary), code_only_spans=[("lib/thing.js", 2)])
    assert not refusals
    assert rows[0].priority == 53 and rows[0].eligible is False


def test_novelty_is_decided_by_span_never_by_similarity():
    from deixon_engine.blend.anchors import Anchor
    anchor = Anchor("A1", "q", "f.md", 1, "h", 3, "must", 0.8, ("s",))
    assert novelty(anchor, [("a.js", 10)], None)[0] == 1.0
    assert novelty(anchor, [("a.js", 10)], [("a.js", 10)])[0] == 0.0
    assert novelty(anchor, [("a.js", 10)], [("a.js", 99)])[0] == 0.5
    assert novelty(anchor, [("a.js", 10)], [("b.js", 10)])[0] == 1.0


def test_the_python_reader_locates_the_same_shape_through_ast():
    record = instruction_slices(_root("python"), control_root=_root("python"), check_model=False)
    finding = next(r for r in record["rows"] if r["verdict"] == "ABSENT")
    assert finding["anchor"]["quote"].startswith("- `archive` must be an absolute path")
    assert finding["subjects"][0]["unguarded"][0]["at"] == "journal/writer.py:20"


def test_the_refusal_vocabulary_is_closed():
    with pytest.raises(ValueError):
        Refused("made-up-reason", "about", None, "scope", "missing", "next")
    record = instruction_slices(_root("unguarded"), control_root=_root("guarded"), check_model=False)
    assert {r["refused"] for r in record["refusals"]} <= REFUSAL_CODES


# ----------------------------------------------------------------------------------------------------- census


def test_the_census_prints_its_universe_and_admits_an_absence_only_with_the_control_passed():
    record = instruction_slices(_root("unguarded"), control_root=_root("guarded"), check_model=False)
    census = record["census"]
    assert census["control"]["verdict"] == "PASSED" and census["control"]["enforced"] >= 1
    assert census["counts"]["absent"] == 1 and census["counts"]["unresolved"] == 1
    assert census["verdict"] == "S6 finding admissible"
    assert "W4" in census["writer_universe"]


def test_a_control_that_cannot_find_its_guard_refuses_the_whole_census():
    boundary = discover(_root("unguarded"))
    census = run_census(boundary, reader_for(boundary), control_root=_root("unguarded"))
    assert census.verdict == "REFUSED census-control-failed"
    assert census.refusal.reason == "census-control-failed"
    # the refusal is the answer: the rows are printed for a reader to see, and none of them is admissible. The
    # next step is the repair (design §6: "nearest admissible next step"), and it carries the admissibility gate:
    # no S6 row is admissible until the census's own guard reading is fixed.
    assert "fix the census's guard reading" in census.refusal.next_step
    assert "before any S6 row is admissible" in census.refusal.next_step


def test_a_tree_with_no_in_scope_writer_gets_neither_a_finding_nor_a_clean_bill():
    boundary = discover(_root("prose-only"))
    census = run_census(boundary, reader_for(boundary), control_root=_root("guarded"))
    assert census.verdict == "REFUSED s6-census-undetermined"
    assert census.refusal.reason == "census-undetermined"


def test_a_stream_write_is_not_a_file_writer(tmp_path):
    tree = _tree(tmp_path, {
        "package.json": '{"name": "t", "main": "index.js"}',
        "index.js": "module.exports = require('./lib/s');\n",
        "lib/s.js": "const fs = require('fs');\n"
                    "function s(socket, buf) { socket.write('x'); buf.write('y'); fs.writeFileSync('/a/b', 'z'); }\n"
                    "module.exports = s;\n",
        "AGENTS.md": "### s\n\n- `socket` must be a stream.\n",
    })
    boundary = discover(tree)
    census = run_census(boundary, reader_for(boundary), control_root=_root("guarded"))
    assert [w.call for w in census.writers if w.verdict != "DECLARED-OUT"] == ["fs.writeFileSync"]


# ------------------------------------------------------------------------------------------------------ model


def test_the_model_cites_the_anchor_and_the_code_and_its_control_holds():
    record = instruction_slices(_root("unguarded"), control_root=_root("guarded"), check_model=True)
    model = record["model"]
    assert model["verdict"] == "COUNTEREXAMPLE" and model["witness"] == "SAT"
    assert model["control"]["verdict"] == "HOLDS"      # the ENFORCED subjects only: the assert can pass
    assert model["cap"] == "model-level"
    text = model["model"]
    assert "-- @req" in text and "WitnessStep" in text and "check ObligationKept" in text
    assert "AGENTS.md:16" in text and "lib/ledger.js" in text


def test_the_model_refuses_when_its_witness_is_vacuous():
    """With no located step there is nothing to be non-vacuous about: an engine error, never a clean pass."""
    with pytest.raises(ValueError):
        M.emit_model([])


def test_the_record_says_what_it_is_and_what_it_does_not_do():
    record = instruction_slices(_root("unguarded"), control_root=_root("guarded"), check_model=False)
    assert record["slice"] == "instruction-code-blend"
    joined = " ".join(record["notes"])
    assert "static only" in joined and "model-level" in joined and "no correspondence" in joined
    assert "S1-release-before-return" in record["patterns_not_in_this_cut"]


def test_a_subject_with_too_many_sites_is_refused_rather_than_attributed(tmp_path):
    calls = "".join("  f(options.x);\n" for _ in range(MAX_SUBJECT_SITES + 1))
    tree = _tree(tmp_path, {
        "package.json": '{"name": "t", "main": "index.js"}',
        "index.js": "module.exports = require('./lib/m');\n",
        "lib/m.js": f"function m(options) {{\n{calls}}}\nmodule.exports = m;\n",
        "AGENTS.md": "### m(options)\n\n- `x` must be a number.\n",
    })
    record = instruction_slices(tree, control_root=_root("guarded"), check_model=False)
    assert any(r["refused"] == "ambiguous-or-unresolved-subject" for r in record["refusals"])


# ------------------------------------------------------------------------------------------------- composition


def test_a_code_only_tree_is_refused_at_zero_percent_with_a_scope_note(tmp_path):
    """The 0% pole (no instruction boundary) is a refusal with a construct-scope note, never a finding or a
    silent pass; the slice entry point refuses it as well."""
    tree = composition_trees(tmp_path)["pct0"]
    comp = measure_composition(tree)
    assert comp["blend_percentage"] == 0 and comp["sample"] == 0
    assert comp["verdict"] == "REFUSED" and comp["refusal"] == "no-instruction-half"
    assert "never a verdict" in comp["scope_note"] and "scope note" in comp["scope_note"]
    assert blend_percentage(tree) == 0
    with pytest.raises(BlendRefused):
        instruction_slices(tree)


def test_an_instruction_only_tree_is_refused_at_hundred_percent_with_a_scope_note(tmp_path):
    """The 100% pole (instructions with no production entry point) is the symmetric refusal; no finding is
    reported and the tree's class is not decided by the scope note."""
    tree = composition_trees(tmp_path)["pct100"]
    comp = measure_composition(tree)
    assert comp["blend_percentage"] == 100 and comp["sample"] == 100
    assert comp["verdict"] == "REFUSED" and comp["refusal"] == "no-code-half"
    assert "never a verdict" in comp["scope_note"] and "no production entry point" in comp["scope_note"]
    assert blend_percentage(tree) == 100
    with pytest.raises(BlendRefused):
        instruction_slices(tree)


@pytest.mark.parametrize("percentage", [10, 50, 90])
def test_composition_reports_each_sampled_interior_point_and_the_slice_carries_it(tmp_path, percentage):
    """At each sampled interior point the reader measures the instruction share and the slice record, its
    census and its plain-words summary all report that composition; no finding is invented."""
    tree = composition_trees(tmp_path)[f"pct{percentage}"]
    comp = measure_composition(tree)
    assert comp["verdict"] == "MIXED" and comp["blend_percentage"] == percentage
    assert comp["instruction_lines"] + comp["code_lines"] > 0
    assert comp["instruction_lines"] * 100 == percentage * (comp["instruction_lines"] + comp["code_lines"])
    assert comp["code_percentage"] == 100 - percentage
    record = instruction_slices(tree, control_root=_root("guarded"), check_model=False)
    assert record["composition"] == comp
    assert record["census"]["composition"]["blend_percentage"] == percentage
    assert record["findings"] == []
    assert f"{percentage}% instruction" in summary(record)


def test_the_installed_hook_report_line_names_the_measured_composition(tmp_path):
    """The installed post-commit hook prints the composition line from the same measurement: an interior
    point names its share and counts, and a pole names its refusal and construct-scope note."""
    from deixon_engine.guard.hook import blend_line
    trees = composition_trees(tmp_path)
    line = report_line(trees["pct10"])
    assert line == ("10% instruction / 90% code; MIXED (1 instruction lines, 9 code lines)")
    assert blend_line(str(trees["pct50"])).strip() == ("50% instruction / 50% code; MIXED "
                                                       "(1 instruction lines, 1 code lines)")
    pole = blend_line(str(trees["pct0"]))
    assert "0% instruction / 100% code; REFUSED no-instruction-half" in pole, pole
    assert "never a verdict" in pole and "construct scope" in pole, pole


def test_composition_is_recomputed_from_the_tree_and_not_stored(tmp_path):
    """The percentage moves when the tree's instruction half grows: it is a measurement of the tree."""
    tree = composition_trees(tmp_path)["pct10"]
    assert measure_composition(tree)["blend_percentage"] == 10
    with (tree / "AGENTS.md").open("a") as handle:
        for i in range(8):
            handle.write(f"<!-- added {i} -->\n")
    assert measure_composition(tree)["blend_percentage"] == 50


# -------------------------------------------------------------------------------------------------- MCP surface


def _mcp_blend_body(tree) -> dict:
    note_stateless(str(tree), "the blend MCP-surface test drives instruction_slices after a note_stateless")
    server = SERVER_MODULE.build_server(prerequisite_problems=[])
    result = asyncio.run(server.call_tool("instruction_slices", {"root": str(tree)}))
    assert not result.is_error, f"instruction_slices answered a transport error: {result}"
    text = "".join(getattr(block, "text", "") for block in (result.content or []))
    return json.loads(text)


def test_the_mcp_blend_surface_reports_rows_controls_and_census():
    """The positive MCP surface: call_tool("instruction_slices") on the guarded and unguarded fixtures
    returns the same subject/obligation rows, controls and census keys the library tests assert."""
    guarded = _mcp_blend_body(_root("guarded"))
    assert "refused" not in guarded
    assert [r["verdict"] for r in guarded["rows"]] == ["ENFORCED", "ENFORCED", "ENFORCED"]
    assert [s["subject"] for r in guarded["rows"] for s in r["subjects"]] == ["root", "root", "archive"]
    assert guarded["findings"] == []
    assert guarded["controls"]["enforced_rows"] == 3
    assert {"control", "counts", "verdict", "writer_universe"} <= set(guarded["census"])

    unguarded = _mcp_blend_body(_root("unguarded"))
    assert "refused" not in unguarded
    finding = next(r for r in unguarded["rows"] if r["verdict"] == "ABSENT")
    assert finding["anchor"]["quote"].startswith("- `archive` must be an absolute path")
    assert finding["subjects"][0]["subject"] == "archive"
    assert finding["subjects"][0]["unguarded"][0]["at"] == "lib/ledger.js:24"
    assert finding["priority"] == 93 and finding["eligible"] is True
    assert unguarded["findings"] == [finding["row"]]
    assert unguarded["controls"]["enforced_rows"] == 2
    assert {"control", "counts", "verdict", "writer_universe"} <= set(unguarded["census"])


# ----------------------------------------------------------------------------------------- break verification


def test_every_break_verification_row_bites_the_test_it_names(tmp_path):
    """Rule 12's replay: one textual patch per row over the module it names, and the row's own test as a probe.

    A row whose probe still passes -- or whose patch no longer matches the module -- is a row that is not a
    gate, and the failure message renders the table from the rows themselves."""
    verdicts = measure_all(MUTATIONS, tmp_path / "measure", fixtures(tmp_path))
    assert [v.row.name for v in verdicts] == ["constructor-guard-not-on-the-path",
                                             "option-read-filter-dropped", "census-control-always-passes",
                                             "modality-must-before-must-not", "model-control-never-run",
                                             "composition-poles-reported-as-mixed",
                                             "composition-percentage-counts-ignored",
                                             "hook-report-line-wrong-percentage",
                                             "composition-omitted-from-slice-record",
                                             "score-threshold-admits-below-threshold",
                                             "novelty-span-overlap-reported-as-new",
                                             "max-subject-sites-refusal-dropped",
                                             "pronoun-anchors-an-empty-subject",
                                             "registry-export-stays-on-entry-file"]
    assert all(v.bit for v in verdicts), render(verdicts, only_unmeasured=True)
