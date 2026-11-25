"""ask_user's form text stays compact -- one line per part, no blank lines -- because claude-code 2.1.220 lost a
form's Accept line, and hung, on a 9-line text."""

from deixon_engine.mcp.server import CHOICES_HINT, question_form

H = ("Form test H: which of these does the form show you?",
     "This checks the copyable choices without an apostrophe. Type an answer or its number.",
     None, ["A numbered list in the text", "No list at all", "Something else"])


def test_the_owners_test_h_drops_from_nine_lines_to_three():
    text = question_form(*H)
    assert text.splitlines() == [
        "Form test H: which of these does the form show you?",
        "This checks the copyable choices without an apostrophe. Type an answer or its number.",
        "Possible answers: 1) A numbered list in the text; 2) No list at all; 3) Something else — " + CHOICES_HINT]


def test_every_part_is_one_line_and_there_is_never_a_blank_line():
    text = question_form("Is this\nallowed?", "Line one of the details.\n\nLine two.",
                         ["Dana submits an expense.", "", "Dana approves it."], ["Yes", "No"])
    lines = text.splitlines()
    assert len(lines) == 4 and all(line.strip() for line in lines)
    assert lines == ["Is this allowed?", "Line one of the details. Line two.",
                     "Example situation: Dana submits an expense.; Dana approves it.",
                     "Possible answers: 1) Yes; 2) No — " + CHOICES_HINT]


def test_a_question_alone_is_one_line():
    assert question_form("Two loans?") == "Two loans?"
