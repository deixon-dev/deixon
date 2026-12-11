"""An Alloy keyword used as a name: refused with the name, never a crash.

A model that names a field `no` (or a signature, a predicate or an argument for any of Alloy's
reserved words) cannot be parsed: Alloy reports "There are 1 possible tokens that can appear here:
}" and points at a brace, never at the name. The analysis used to pass that up as an exception, so
the caller saw a crash where every other refusal in the engine gives a reason. These tests hold
both halves: the model a person wrote is refused with the name, its line and what to do, and the
model deixon writes from a schema has the name escaped so it stays usable.
"""

from __future__ import annotations

import shutil

import pytest

from deixon_engine.alloy.names import RESERVED, escape, is_reserved, refusal_message, sites
from deixon_engine.checker.alloy import run_alloy, run_alloy_text
from deixon_engine.datamodel.model import generate
from deixon_engine.datamodel.schema import read_schema
from deixon_engine.errors import AlloyNameRefused, Refusal
from deixon_engine.index.python import build_index
from deixon_engine.mcp.server import build_server
from deixon_engine.refine.analysis import analyse_alloy

# A model of the shape prose produces: one sig, a few fields, a fact and an assert, and a witness.
# Only the field name differs between the two fixtures below.
MODEL = """module store

sig Record {{
  {zero}: one Count,
  holds: lone Answer,
  owner: lone Slot
}}
sig Count {{}}
sig Answer {{}}
sig Slot {{}}

-- @req R1
fact NeverZero {{
  all r: Record | no r.{zero} or some r.holds
}}

-- @req R2
assert OneOwner {{
  all s: Slot | lone r: Record | r.owner = s
}}
check OneOwner for 3

run {{}} for 3
"""

REQS = """# Requirements

R1. A record is never held without a count.
R2. A slot is owned by at most one record.
"""


def _write(tmp_path, zero="zero"):
    model = tmp_path / "store.als"
    model.write_text(MODEL.format(zero=zero))
    reqs = tmp_path / "requirements.md"
    reqs.write_text(REQS)
    return model, reqs


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


# ---------------------------------------------------------------- the refusal, and its shape

def test_a_keyword_field_is_refused_with_its_name_and_line(tmp_path):
    model, reqs = _write(tmp_path, zero="no")
    with pytest.raises(AlloyNameRefused) as e:
        analyse_alloy(model, reqs)
    said = str(e.value)
    assert "`no`" in said and "line 4" in said and "signature `Record`" in said
    assert "store.als" in said and "no_" in said          # the file, and the rename to make
    assert said.rstrip().endswith(".") and said.count(".") >= 2, said   # a sentence, not a token
    assert isinstance(e.value, Refusal)                   # a refusal-shaped answer, not a crash


def test_the_analysis_tool_returns_the_refusal_instead_of_raising(tmp_path):
    model, reqs = _write(tmp_path, zero="no")
    out = _tool("analyse_requirements")(model=str(model), requirements=str(reqs))
    assert out["refused"] == "AlloyNameRefused" and "`no`" in out["reason"], out


def test_the_same_model_with_an_ordinary_field_is_analysed_as_before(tmp_path):
    model, reqs = _write(tmp_path)                          # `zero`, not a keyword
    out = _tool("analyse_requirements")(model=str(model), requirements=str(reqs))
    assert "refused" not in out
    assert any(f["kind"] == "consequence" and f["element"] == "check OneOwner" for f in out["findings"]), out
    assert out["coverage"]["R1"] == ["fact NeverZero"]


def test_the_checker_tool_refuses_before_alloy_runs(tmp_path):
    model, _ = _write(tmp_path, zero="no")
    with pytest.raises(AlloyNameRefused):
        run_alloy(model)                                    # the one choke point every run passes
    out = _tool("alloy_check")(model=str(model))
    assert out["refused"] == "AlloyNameRefused", out


@pytest.mark.skipif(shutil.which("java") is None, reason="needs the Java toolchain")
def test_an_ordinary_name_still_runs(tmp_path):
    model, _ = _write(tmp_path)
    run = run_alloy(model)
    assert not run.timed_out and all(c.error is None for c in run.commands)


# ---------------------------------------------------------------- the class, not the instance

@pytest.mark.parametrize("word", sorted(RESERVED))
def test_every_reserved_word_is_refused_as_a_field(word):
    """Alloy rejects every word in the list as a field (probed on 6.2.0), so every one is refused."""
    assert is_reserved(word)
    found = sites(MODEL.format(zero=word))
    assert [s.name for s in found if s.kind == "field"] == [word]


def test_a_keyword_is_found_as_a_signature_predicate_argument_and_command_name():
    found = sites("""module m
sig no {}
sig S { fine: one no }
pred run[s: S, some: S] { s.fine in some }
fact in { }
assert let { }
run no for 3
""")
    kinds = {(s.kind, s.owner, s.name) for s in found}
    assert ("sig", "", "no") in kinds
    assert ("pred", "", "run") in kinds
    assert ("param", "run", "some") in kinds
    assert ("fact", "", "in") in kinds
    assert ("assert", "", "let") in kinds
    assert ("run", "", "no") in kinds


def test_a_keyword_bound_by_a_quantifier_or_let_is_found_and_one_sig_is_not():
    bound = sites("sig S { fine: one T }\nsig T {}\nfact F { all no: S | no in T }\nlet named = 1 2\n")
    assert [s.kind for s in bound] == ["variable"] and bound[0].name == "no"
    assert sites("one sig Only {}\nsig S { fine: one Only }\nfact F { some s: S | s.fine = s.fine }\n") == []


def test_a_multi_name_and_a_var_field_are_both_read_as_names():
    assert [s.name for s in sites("sig S { no, some: lone T }\nsig T {}\n")] == ["no", "some"]
    assert [s.name for s in sites("sig S { var no: one T }\nsig T {}\n")] == ["no"]


@pytest.mark.parametrize("legal", [
    "sig S { pre: one Int, post: one Int }\n",                       # a type name after the colon
    "sig S { f: set T }\nsig T {}\npred p[disj a, b: S] { a = b }\n",   # `disj` is a modifier, not a name
    "sig S { f: set T }\nsig T {}\nfact F { some s: S | s.f[ none ] = s.f[none] }\n",  # a box join in a body
    "one sig Only {}\nsig S { f: one Only }\n",
])
def test_a_legal_model_is_never_refused(legal):
    assert sites(legal) == []


def test_a_refusal_lists_at_most_four_sites_and_says_how_many_more():
    found = sites("sig S { no: one T, some: lone T, in: lone T, let: lone T, fact: lone T }\nsig T {}\n")
    said = refusal_message(found, "many.als")
    assert "and 1 more" in said and said.count(" is a field of signature") == 4, said


# ---------------------------------------------------------------- what deixon generates is escaped

def _schema(tmp_path, ddl):
    (tmp_path / "schema.sql").write_text(ddl)
    ix = build_index(tmp_path)
    return ix, read_schema(ix)


def test_a_generated_model_escapes_a_keyword_column_where_it_is_declared_and_used(tmp_path):
    ix, schema = _schema(tmp_path, """
CREATE TABLE record (
  id INTEGER PRIMARY KEY,
  no INTEGER NOT NULL UNIQUE,
  some TEXT NOT NULL UNIQUE
);
""")
    text = generate(ix, schema).text
    assert "no_: one RecordNoValue" in text and "some_: one RecordSomeValue" in text
    assert "a.no_ & b.no_" in text and "a.some_ & b.some_" in text     # the fact uses the same name
    assert "record.no is `no_`" in text                                  # and the header says which
    assert sites(text) == []


def test_a_column_already_named_like_the_escaped_one_does_not_collide(tmp_path):
    ix, schema = _schema(tmp_path, """
CREATE TABLE record (
  id INTEGER PRIMARY KEY,
  no INTEGER NOT NULL UNIQUE,
  no_ INTEGER NOT NULL UNIQUE
);
""")
    text = generate(ix, schema).text
    assert "no_: one RecordNoValue" in text and "no__: " in text


@pytest.mark.skipif(shutil.which("java") is None, reason="needs the Java toolchain")
def test_the_generated_model_with_a_keyword_column_parses(tmp_path):
    ix, schema = _schema(tmp_path, """
CREATE TABLE record (id INTEGER PRIMARY KEY, no INTEGER NOT NULL UNIQUE,
                     owner_id INTEGER NOT NULL REFERENCES owner(id));
CREATE TABLE owner (id INTEGER PRIMARY KEY);
""")
    run = run_alloy_text(generate(ix, schema).text, timeout=120, name="DataModel")
    assert not run.timed_out and all(c.error is None for c in run.commands)


# ---------------------------------------------------------------- the escape itself

def test_escape_is_deterministic_and_avoids_a_taken_name():
    assert escape("no") == "no_"
    assert escape("owner") == "owner"
    assert escape("_x") == "_x"                     # an underscore is part of the name, not trimmed
    assert escape("created_") == "created_"
    assert escape("no", {"no_"}) == "no__"
    assert escape("no", {"no_", "no__"}) == "no___"
    assert escape("not-an-identifier") == "not_an_identifier"
    assert escape("9lives") == "x_9lives"


# ---------------------------------------------------------------- generated skeletons (code mode)

VAULT = """class Vault:
    def __init__(self):
        self.items = set()

    def add(self, {argument}):
        self.items.add({argument})

    def {guard}(self, key) -> bool:
        return key in self.items
"""


def _skeleton(tmp_path, *, guard="has", argument="x"):
    (tmp_path / "vault.py").write_text(VAULT.format(guard=guard, argument=argument))
    from deixon_engine.skeleton.alloy import generate
    return generate(build_index(tmp_path), "vault.Vault", pattern="consistency-coherence")


def test_a_generated_guard_named_for_a_keyword_is_escaped(tmp_path):
    sk = _skeleton(tmp_path, guard="run")          # a method called run is a guard, not an operation
    assert "pred run_[s: State, key: Elem] {" in sk.text and "pred run[" not in sk.text
    assert sites(sk.text) == []


def test_a_generated_argument_named_for_a_keyword_keeps_the_hand_written_stub(tmp_path):
    sk = _skeleton(tmp_path, argument="no")
    assert ", no: " not in sk.text and "pred Op_add[s, s2: State, t: Thread] {" in sk.text
    assert any("argument no is an Alloy keyword" in n for n in sk.skipped), sk.skipped
    assert sites(sk.text) == []


@pytest.mark.skipif(shutil.which("java") is None, reason="needs the Java toolchain")
def test_a_generated_skeleton_for_a_class_with_keyword_names_parses(tmp_path):
    sk = _skeleton(tmp_path, guard="run", argument="no")
    run = run_alloy_text(sk.text, timeout=120, name="VaultStruct")
    assert not run.timed_out and all(c.error is None for c in run.commands)


# ---------------------------------------------------------------- an unreadable model is not this refusal

def test_a_missing_model_is_the_old_error_not_a_name_refusal(tmp_path):
    from deixon_engine.errors import SpecError
    with pytest.raises(SpecError) as e:
        run_alloy(tmp_path / "absent.als")
    assert type(e.value) is SpecError                  # the run's own error, exactly as before the change


# ---------------------------------------------------------------- both tools that analyse a model

def test_done_check_returns_the_refusal_too(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "a one-shot model check in a test")
    model, reqs = _write(tmp_path, zero="no")
    out = _tool("done_check")(root=str(tmp_path), model=str(model), requirements=str(reqs))
    assert out["refused"] == "AlloyNameRefused" and "`no`" in out["reason"], out


def test_a_quantifier_name_list_and_an_enum_member_are_found():
    assert [s.name for s in sites("sig S {}\nfact F { all a, no: S | no = a }\n")] == ["no"]
    assert [s.name for s in sites("sig S {}\nfact F { all disj a, no: S | a = no }\n")] == ["no"]
    assert [s.name for s in sites("sig S {}\nenum E { x, no }\n")] == ["no"]


def test_expect_is_on_the_list_because_alloy_rejects_it():
    assert is_reserved("expect")
    assert [s.name for s in sites("sig S { expect: one S }\n")] == ["expect"]


def test_a_module_named_for_a_keyword_is_found():
    assert [(s.kind, s.name) for s in sites("module no\nsig S {}\n")] == [("module", "no")]
    assert sites("module store/inner\nsig S {}\n") == []


def test_a_private_modifier_is_not_a_name_and_a_keyword_bound_in_a_comprehension_is():
    # `private f: one S` and `pred p[private x: S]` are Alloy's own use of the word, not a name
    assert sites("sig S { private f: one T }\nsig T {}\n") == []
    assert sites("sig S {}\npred p[private x: S] { x = x }\n") == []
    assert [s.name for s in sites("sig S { private: one S }\n")] == ["private"]
    assert [(s.kind, s.name) for s in sites("sig S {}\nfun g: set S { {no: S | some no} }\n")] == [("variable", "no")]
    assert sites("sig S {}\nfun g: set S { {x: S | x in S} }\n") == []


def test_a_reserved_type_name_in_an_argument_list_is_not_a_binding():
    # `a: one Int, b: one Int` is two arguments of type Int, not a quantifier binding `Int`
    assert sites("sig S { f: one Int }\npred p[a: one Int, b: one Int] { a = b }\nrun p for 3\n") == []
    assert sites("sig S {}\nfun f[a: some S, b: some S]: S { a }\n") == []


def test_two_guards_that_escape_to_the_same_name_stay_distinct(tmp_path):
    (tmp_path / "vault.py").write_text("""class Vault:
    def __init__(self):
        self.items = set()

    def run(self) -> bool:
        return len(self.items) > 0

    def run_(self) -> bool:
        return len(self.items) == 0
""")
    from deixon_engine.skeleton.alloy import generate
    sk = generate(build_index(tmp_path), "vault.Vault", pattern="consistency-coherence")
    assert "pred run_[s: State] {" in sk.text and "pred run__[s: State] {" in sk.text
    assert sites(sk.text) == []


@pytest.mark.skipif(shutil.which("java") is None, reason="needs the Java toolchain")
def test_the_collision_free_skeleton_parses(tmp_path):
    (tmp_path / "vault.py").write_text("""class Vault:
    def __init__(self):
        self.items = set()

    def run(self) -> bool:
        return len(self.items) > 0

    def run_(self) -> bool:
        return len(self.items) == 0
""")
    from deixon_engine.skeleton.alloy import generate
    sk = generate(build_index(tmp_path), "vault.Vault", pattern="consistency-coherence")
    run = run_alloy_text(sk.text, timeout=120, name="VaultStruct")
    assert not run.timed_out and all(c.error is None for c in run.commands)
