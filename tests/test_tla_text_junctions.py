"""A bulleted ``/\\`` list whose item opens a junction list of its own (TLA+'s column rule).

``tla/text.top_level_conjuncts`` split the inner bullets of a nested ``\\/`` list as if they were top level
(a ``Finish`` action: ``/\\ \\/ /\\ s' = "open" ...``), so ``confirm.schedule_of`` read a branch's write as
unconditional. An item that opens a nested list ends only at a bullet at or left of the list's column."""
from deixon_engine.tla.text import top_level_conjuncts, top_level_disjuncts

NESTED = """/\\ pc = "f"
/\\ \\/ /\\ s \\in {"a", "b"}
      /\\ s' = "open"
   \\/ /\\ s = "a"
      /\\ s' = "closed"
/\\ pc' = "g\""""


def test_a_nested_disjunction_list_is_one_conjunct():
    parts = top_level_conjuncts(NESTED)
    assert len(parts) == 3 and parts[0] == 'pc = "f"' and parts[2] == "pc' = \"g\""
    assert parts[1].startswith("\\/") and "s' = \"closed\"" in parts[1]
    assert len(top_level_disjuncts(parts[1])) == 2


def test_plain_bullets_and_infix_conjunctions_still_split():
    assert top_level_conjuncts("/\\ a\n/\\ b /\\ c") == ["a", "b", "c"]
    assert top_level_conjuncts("a /\\ b") == ["a", "b"]


def test_a_deeper_bullet_inside_an_item_belongs_to_it():
    body = "/\\ x = 1\n/\\ IF y THEN z' = 1 ELSE z' = 2\n/\\ w = 1"
    assert top_level_conjuncts(body)[1].startswith("IF y")
