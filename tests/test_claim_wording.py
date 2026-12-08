"""The public claim about running code stays narrowed, and its exceptions are inventoried.

deixon never runs the code it reads to reach a verdict. Two paths may run code and
neither reaches a verdict: ``model_derived_tests`` (the one *fresh-run* exception, an
agent-written adapter used as guidance) and the recorded-call replay (with
``DEIXON_REPLAY`` set, a ``reproduce_*`` call recorded before the static-only change
re-runs code from its tree). SECURITY.md names both, and no page claims there is
only one path.

This is a wording check over named pages, not a proof over the repository. It pins the
claim and the fresh-run exception on the entry pages, guards the exception inventory on
SECURITY.md, and scans public prose for the documented no-run phrasing family:

    never runs/executes, does not run/execute, is never|not run/executed,
    without running/executing, no code is run/executed, nothing runs|executes
    the code

about ``code`` or ``it``, in a sentence whose subject is deixon (or the tool, engine or
server), in a bare opening about "the code", or with a second-person object ("your
code") whatever the subject. The scan set is every root-level markdown file except a
local, git-ignored overlay, ``docs/**`` and the skills' prose; engine-code tool
descriptions are out of scope, and a paraphrase outside the family above can pass. The
family is the contract, not the English language.

False-positive policy, for a differently-qualified absolute (``deixon never runs it:
confirmation is static``): it is reported, not guessed at. A sentence is qualified only
by a documented form — the exception named, or the verdict boundary (``to reach a
verdict``, ``as guidance``, ``not as a verdict``) — in its own sentence or the one
after it. Any other qualification, including a trailing justification, does not narrow
the absolute (that sentence's literal claim is still "never runs it", which is the old
false claim), so the author either writes a documented form or adds an ``ALLOWED`` line:
reviewed prose that must still match, so an entry cannot outlive its line.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

EXCEPTION = ("model_derived_tests", "agent-written adapter", "guidance")
ENTRY_PAGES = (
    "README.md",
    "docs/user-manual/glossary.md",
    "docs/user-manual/key-concepts.md",
)

# A no-run predicate that is about code, in the documented phrasing family: the negated
# run/execute verb in any auxiliary form, "without running", "no code is run", "nothing
# runs the code".
_RUN = r"(?:runs?|executes?)"
_RAN = r"(?:run|executed?)"
_NO_RUN = re.compile(
    r"(?i)\b(?:"
    rf"(?:never|not)\s+(?:ever\s+)?{_RUN}"                              # never runs, does not run
    rf"|(?:is|are|was|were|be|been|has|have|had)\s+(?:never|not)\s+{_RAN}"  # is never run
    r"|without\s+(?:ever\s+)?(?:running|executing)"                    # without running it
    rf"|no\s+(?:code|part of it)\s+(?:(?:is|are)\s+)?(?:ever\s+)?{_RAN}"  # no code is run
    r"|(?:nothing|nobody)\s+(?:ever\s+)?(?:runs?|executes?)"           # nothing runs it
    r")\b"
)
# The same predicate with no actor at all: the sentence is the claim by itself.
_NO_RUN_BARE = re.compile(
    r"(?i)\bthe code is never run\b|\bnothing (?:is )?(?:ever )?(?:runs?|executes?) the code\b"
    r"|\bno code (?:is |are )?(?:ever )?(?:run|executed?)\b"
)
_CODE_OR_IT = re.compile(r"(?i)\b(?:code|it)\b")
# Second-person objects name the reader's code directly: always the claim,
# whatever the sentence's grammatical subject ("It", "This tool", "deixon").
_STRONG_OBJECT = re.compile(r"(?i)\b(?:your|the user's|the person's) code\b")
# The exception is named, substantively, in the sentence or the one after it.
_EXCEPTION_TOKENS = re.compile(
    r"(?i)to reach a verdict|as guidance|not as a verdict|model_derived_tests"
    r"|recorded-call replay|agent-written adapter"
)
_EXCEPTION_OPENS = re.compile(r"(?i)^\s*(?:the )?(?:one )?exception\b|^\s*except\b")
# Who the claim is about: a sentence about a pool or a fixture is not this claim.
_SUBJECT = re.compile(
    r"(?i)\b(?:deixon|the tool|this tool|the engine|this engine|the server|this server)\b"
)
_BARE_OPENING = re.compile(r"(?i)^\s*(?:the code|code|nothing|it)\b")
_CONTEXT = re.compile(r"(?i)\b(?:deixon|the tool|the engine|the server|static-only|statically confirmed)\b")

#: (path, substring): a legitimate line the phrase list would otherwise flag.
#: Each entry must still match, so an exemption cannot outlive its line.
ALLOWED: dict[str, tuple[str, ...]] = {}

_ABBREV = re.compile(r"(?i)\b(?:e\.g|i\.e|etc|cf|vs)\.(?=\s|$|[,;)])")
_PROTECT = "\u2024"


def _paragraphs(text: str) -> list[str]:
    return [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def _sentences(paragraph: str) -> list[str]:
    protected = _ABBREV.sub(lambda m: m.group(0)[:-1] + _PROTECT, paragraph)
    return [s.replace(_PROTECT, ".").strip() for s in re.split(r"(?<=[.!?])\s+", protected) if s.strip()]


#: A local, git-ignored rules overlay: it exists on one machine only, never in public.
_NOT_PUBLIC = frozenset({"CLAUDE.local.md"})


def _public_docs() -> list[Path]:
    """Every public page the claim can appear on: all of them, so a new page is covered."""
    root_docs = sorted(p for p in ROOT.glob("*.md") if p.name not in _NOT_PUBLIC)
    docs = root_docs + sorted((ROOT / "docs").rglob("*.md"))
    docs += sorted((ROOT / "src" / "deixon_engine" / "skills").glob("*.md"))
    return docs


def _absolute(sentence: str) -> bool:
    if _NO_RUN_BARE.search(sentence):
        return True
    return bool(_NO_RUN.search(sentence) and _CODE_OR_IT.search(sentence))


def _claim_qualified(sentence: str, following: str = "") -> bool:
    if _EXCEPTION_TOKENS.search(sentence):
        return True
    return bool(_EXCEPTION_OPENS.match(following) and _EXCEPTION_TOKENS.search(following))


def _allowed(path: str, sentence: str, allowed: dict[str, tuple[str, ...]]) -> bool:
    return any(needle in sentence for needle in allowed.get(path, ()))


def violations(path: str, text: str, allowed: dict[str, tuple[str, ...]] | None = None) -> list[str]:
    allowed = ALLOWED if allowed is None else allowed
    out = []
    for paragraph in _paragraphs(text):
        sentences = _sentences(paragraph)
        context = bool(_CONTEXT.search(paragraph))
        for i, sentence in enumerate(sentences):
            if sentence.lstrip().startswith("|"):  # a table row, not a claim
                continue
            if not _absolute(sentence):
                continue
            following = sentences[i + 1] if i + 1 < len(sentences) else ""
            if _claim_qualified(sentence, following):
                continue
            strong = bool(_STRONG_OBJECT.search(sentence))
            subject = bool(_SUBJECT.search(sentence))
            bare = bool(_BARE_OPENING.match(sentence) and (context or strong))
            bare_phrase = bool(_NO_RUN_BARE.search(sentence) and (context or strong))
            if not (strong or subject or bare or bare_phrase):
                continue
            if _allowed(path, sentence, allowed):
                continue
            out.append(f"{path}: {sentence!r}")
    return out


def test_entry_pages_state_the_claim_and_the_exception():
    for name in ENTRY_PAGES:
        text = (ROOT / name).read_text(encoding="utf-8")
        flat = re.sub(r"\s+", " ", text)
        stated = False
        for paragraph in _paragraphs(text):
            sentences = _sentences(paragraph)
            for i, sentence in enumerate(sentences):
                if "never runs" in sentence.lower() and _claim_qualified(
                    sentence, sentences[i + 1] if i + 1 < len(sentences) else ""
                ):
                    stated = True
        assert stated, f"{name} does not state the narrowed claim"
        for phrase in EXCEPTION:
            assert phrase in flat, f"{name} does not name the exception ({phrase!r})"


def test_security_names_the_exception():
    text = re.sub(r"\s+", " ", (ROOT / "SECURITY.md").read_text(encoding="utf-8"))
    for phrase in EXCEPTION:
        assert phrase in text, f"SECURITY.md does not name the exception ({phrase!r})"


def test_security_inventories_both_paths_that_run_code():
    # Review condition 1: the scope statement is an inventory a reader relies on, so it
    # says "fresh-run" of model_derived_tests and names the recorded-call replay too.
    text = re.sub(r"\s+", " ", (ROOT / "SECURITY.md").read_text(encoding="utf-8"))
    assert re.search(r"(?i)fresh-run exception", text), \
        "SECURITY.md does not scope the exception to a fresh run"
    assert "recorded-call replay" in text, "SECURITY.md does not name the recorded-call replay"
    assert "DEIXON_REPLAY" in text, "SECURITY.md does not say what enables the replay"


def test_no_public_doc_carries_an_unqualified_absolute():
    found = []
    for path in _public_docs():
        found += violations(str(path.relative_to(ROOT)), path.read_text(encoding="utf-8"))
    assert found == [], "\n".join(found)


def test_allowed_entries_still_match():
    for path, needles in ALLOWED.items():
        text = (ROOT / path).read_text(encoding="utf-8")
        for needle in needles:
            assert needle in text, f"stale ALLOWED entry: {path}: {needle!r}"


def test_the_guard_spares_a_fixture_pronoun_and_a_qualified_rewording():
    # Not a claim: an unrelated sentence about a fixture.
    assert violations("fixture.md", "In the fixture the pool never runs it after shutdown.") == []
    # The same claim, correct, with the qualification in the next sentence.
    text = ("deixon never runs your code. The one exception is model_derived_tests: it runs "
            "code through an agent-written adapter, as guidance, and never to reach a verdict.")
    assert violations("README.md", text) == []
    # "e.g." and "i.e." do not end a sentence.
    assert violations("d.md", "deixon never runs your code (e.g. pytest) to reach a verdict.") == []


def test_the_guard_fires_on_each_absolute_form():
    for line in (
        "deixon never runs your code.",
        "deixon does not execute your code.",
        "It never runs your code.",
        "This tool never runs your code.",
        "Statically confirmed: the code is never run.",
        "static-only: nothing runs the code.",
    ):
        assert violations("d.md", line), line


def test_a_decoy_exception_sentence_does_not_qualify_the_absolute():
    for line in (
        "deixon never runs your code. The exception is documented in the FAQ.",
        "deixon never runs your code; there is no one exception.",
    ):
        assert violations("d.md", line), line


def test_the_guard_scans_every_public_root_document():
    # Review condition 2: a root page outside docs/ is a public page. The scan set covers
    # the root directory, so a page added later is guarded without editing this test.
    scanned = {p.name for p in _public_docs() if p.parent == ROOT}
    for name in ("README.md", "SECURITY.md", "AGENTS.md", "CONTRIBUTING.md", "GOVERNANCE.md"):
        assert name in scanned, f"{name} is outside the guard's scan set"
    assert "CLAUDE.local.md" not in scanned, "a local, git-ignored overlay is not public prose"


def test_the_guard_fires_on_the_paraphrase_family():
    # Review condition 2: the old absolute reworded. Each is the same claim about code.
    for line in (
        "deixon never executes your code.",
        "deixon does not run your code.",
        "deixon is never run on your code.",
        "Your code is never run.",
        "deixon reads your code without running it.",
        "deixon never runs code from your tree.",
        "static-only: no code is run.",
        "static-only: nothing executes the code.",
    ):
        assert violations("d.md", line), line


def test_a_differently_qualified_absolute_is_reported_not_guessed():
    # Review condition 3, the false-positive policy: a qualifier the guard does not
    # document (here a trailing justification) does not narrow the absolute, so the
    # sentence is reported and the author writes a documented form or pins an ALLOWED line.
    line = "deixon never runs it: confirmation is static."
    assert violations("d.md", line), line
    assert violations("d.md", line, allowed={"d.md": ("confirmation is static",)}) == []
    # The documented form of the same sentence is accepted as written.
    assert violations("d.md", "deixon never runs it to reach a verdict: confirmation is static.") == []


def test_allowed_suppresses_a_legitimate_line():
    line = "deixon never runs your code."
    assert violations("d.md", line)
    assert violations("d.md", line, allowed={"d.md": ("never runs your code",)}) == []
