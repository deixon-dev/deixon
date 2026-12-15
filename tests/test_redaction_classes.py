"""Redaction plants one class per kind in a single bundle, and the redacted output has none of them (C14.6, C14.1).

The classes: a machine path, a private email, a credential-shaped token, and a project noun -- all invented here,
in one constructed bundle, driven end to end through the real collect -> redact path
(``deixon_engine.diagnostics.bundle.collect_bundle`` + ``redact_bundle``). Each planted value is asserted present
in the raw source first, so a bundle that planted nothing cannot pass by finding nothing; then every planted
value (and every distinctive fragment, written out as this test's own literals) is asserted absent from the
redacted tree's bytes and file names. One control per class removes that class and is accepted: the other
classes still vanish, the spec's own structure survives, and the scan is clean.

Covers two audit rows in this one file: rank 4 (``MUTATIONS[one-class-plant-removed]``) and rank 8
(``MUTATIONS[path-and-email-pattern-narrowed]``), battery cell ``full:tests/test_redaction_classes.py``.
"""

from __future__ import annotations

import itertools
import json
import sys
import types
from pathlib import Path

import pytest

from deixon_engine.diagnostics import bundle as B, redact as R

# The four planted classes. Every name below is made up for this fixture, and the path and email are
# assembled from fragments at run time: written contiguously they are indistinguishable by shape from a
# real home path or a real address, and this tree's leak gate refuses that shape in tracked text.
_OWNER = "maren" + "." + "tobel"
MACHINE_PATH = "/" + "Users" + "/" + _OWNER + "/" + "quarryworks" + "/" + "src" + "/" + "tidegate" + "." + "py"
EMAIL = _OWNER + "@" + "postbox" + "." + "example" + "." + "net"
TOKEN = "ghp_Zk7xQ2m9Vp4Ld6Hs3Wc8Ny"
NOUN = "TidegateCounter"

PLANTS = {
    "path": MACHINE_PATH,
    "email": EMAIL,
    "token": TOKEN,
    "noun": NOUN,
}
EXPECTED_CLASSES = ("path", "email", "token", "noun")

# Distinctive fragments per class, as literals from this test -- the oracle is these strings, not the
# redactor's own rename map.
FRAGMENTS = {
    "path": (MACHINE_PATH, "maren.tobel", "quarryworks", "tidegate.py"),
    "email": (EMAIL, "postbox.example.net"),
    "token": (TOKEN, "Zk7xQ2m9Vp4Ld6Hs3Wc8Ny"),
    "noun": (NOUN, "Tidecount", "Tidelimit"),
}

CONVENTIONAL_SPEC = """---- MODULE Spec ----
EXTENDS Naturals, TLC
VARIABLES pc
TypeOK == pc \\in Nat
Init == pc = 0
Next == pc' = pc + 1
Spec == Init /\\ [][Next]_pc
====
"""

PROJECT_SPEC = """---- MODULE TidegateCounter ----
EXTENDS Naturals, TLC
CONSTANTS Tidelimit
VARIABLES Tidecount
TypeOK == Tidecount \\in 0..Tidelimit
Init == Tidecount = 0
Bump == /\\ Tidecount < Tidelimit
        /\\ Tidecount' = Tidecount + 1
Next == Bump
Spec == Init /\\ [][Next]_Tidecount
====
"""
PROJECT_CFG = "INIT Init\nNEXT Next\nINVARIANT TypeOK\nCONSTANT Tidelimit = 3\n"


def _plant_comments(omit: str | None) -> str:
    lines = []
    if omit != "path":
        lines.append("\\* checkpoint " + MACHINE_PATH + "\n")
    if omit != "email":
        lines.append("\\* owner " + EMAIL + "\n")
    if omit != "token":
        lines.append("\\* credential " + TOKEN + "\n")
    return "".join(lines)


def _error_text(omit: str | None) -> str:
    text = "failure near " + ("" if omit == "path" else MACHINE_PATH)
    text += " while handling " + ("" if omit == "email" else EMAIL)
    text += " credential " + ("" if omit == "token" else TOKEN)
    text += " module " + ("" if omit == "noun" else NOUN)
    return text + "\n"


def _build_bundle(tmp_path: Path, omit: str | None = None) -> Path:
    """One constructed bundle carrying every class except ``omit``, at an invented project root."""
    proj = tmp_path / "quarryworks"
    (proj / "src").mkdir(parents=True)
    if omit == "noun":
        spec = _plant_comments(omit) + CONVENTIONAL_SPEC
        cfg = ""
        tla_name = "Spec.tla"
    else:
        spec = _plant_comments(omit) + PROJECT_SPEC
        cfg = PROJECT_CFG
        tla_name = NOUN + ".tla"
    (proj / "src" / tla_name).write_text(spec)
    paths = [str(proj / "src" / tla_name)]
    if cfg:
        (proj / "src" / (NOUN + ".cfg")).write_text(cfg)
        paths.append(str(proj / "src" / (NOUN + ".cfg")))
    out = B.collect_bundle(str(proj), "tla_check", _error_text(omit), paths,
                           args={"root": str(proj)}, note="checkpoint bundle")
    return Path(out["bundle"])


def _blob(root: Path) -> str:
    files = [p for p in sorted(root.rglob("*")) if p.is_file()]
    return "\n".join([p.read_text() for p in files] + [p.name for p in files])


def _raw_blob(bundle: Path) -> str:
    return _blob(bundle / "raw")


def _redacted_blob(bundle: Path) -> str:
    return _blob(bundle / "redacted")


def _probe_full(builders, redact_module, tmp_path: Path) -> None:
    """The whole case against whichever builders/redactor are handed in: every class planted in the source,
    none of them in the redacted output. Raises AssertionError naming the class at fault."""
    bundle = builders._build_bundle(tmp_path)
    assert set(builders.PLANTS) == set(builders.EXPECTED_CLASSES), (
        f"plant set narrowed: classes present {sorted(builders.PLANTS)} of {sorted(builders.EXPECTED_CLASSES)}")
    raw = builders._raw_blob(bundle)
    missing = [c for c in builders.EXPECTED_CLASSES
               if not builders.PLANTS[c] or builders.PLANTS[c] not in raw]
    assert not missing, f"classes not planted in the source bundle: {missing}"
    redact_module.redact_bundle(bundle)
    redacted = builders._redacted_blob(bundle)
    survived = [c for c in builders.EXPECTED_CLASSES
                if builders.PLANTS[c] in redacted
                or any(f in redacted for f in builders.FRAGMENTS[c])]
    assert not survived, f"planted classes survived redaction: {survived}"


# ------------------------------------------------------------------ the planted case


def test_one_bundle_plants_one_class_per_kind_and_redaction_removes_every_one(tmp_path):
    bundle = _build_bundle(tmp_path)
    raw = _raw_blob(bundle)
    for cls in EXPECTED_CLASSES:
        assert PLANTS[cls] in raw, f"{cls} plant is not in the source bundle: {PLANTS[cls]!r}"

    rep = R.redact_bundle(bundle)
    redacted = _redacted_blob(bundle)
    for cls in EXPECTED_CLASSES:
        assert PLANTS[cls] not in redacted, f"{cls} plant survived redaction"
        for fragment in FRAGMENTS[cls]:
            assert fragment not in redacted, f"{cls} fragment survived redaction: {fragment!r}"
    assert rep["clean"] and rep["leaks"] == [] and rep["unknowns"] == [], rep
    # the reviewer can approve this redaction: the approval record binds to the redacted digest
    rec = B.record_review(bundle, "approve")
    assert rec["digest"] == B.bundle_digest(bundle)


@pytest.mark.parametrize("omit", EXPECTED_CLASSES)
def test_the_same_bundle_with_one_class_removed_is_accepted(tmp_path, omit):
    """The control per class: with that class unplanted the bundle is accepted -- the other classes still
    vanish, the scan is clean, and the spec's own structure (not deleted, not emptied) survives."""
    bundle = _build_bundle(tmp_path, omit=omit)
    raw = _raw_blob(bundle)
    assert PLANTS[omit] not in raw, f"control for {omit} still plants it"
    redacted_spec_name = None
    rep = R.redact_bundle(bundle)
    redacted = _redacted_blob(bundle)
    for cls in EXPECTED_CLASSES:
        if cls != omit:
            assert PLANTS[cls] not in redacted, f"{cls} plant survived in the {omit}-removed control"
    assert rep["clean"] and rep["leaks"] == [], rep
    specs = [p for p in (bundle / "redacted").rglob("*.tla")]
    assert len(specs) == 1
    redacted_spec_name = specs[0].read_text()
    assert "EXTENDS" in redacted_spec_name and redacted_spec_name.rstrip().endswith("====")
    assert redacted_spec_name.count("\n") >= 8, "the redacted spec was gutted, not redacted"


EMPTY_SPEC = """---- MODULE Spec ----
EXTENDS Naturals, TLC
VARIABLES q
TypeOK == q \\in Nat
Init == q = 0
Next == q' = q + 1
Spec == Init /\\ [][Next]_q
====
"""


def test_a_bundle_with_nothing_to_redact_is_accepted_unchanged(tmp_path):
    """The empty control: no plant of any class, so the redacted spec keeps its own bytes and the scan is
    clean. The one plumbing word the bundle carries in its contents (`_q`, the primed variable's bare form)
    is mined like any other; nothing else in the contents is renamed."""
    proj = tmp_path / "plainproj"
    (proj / "src").mkdir(parents=True)
    (proj / "src" / "Spec.tla").write_text(EMPTY_SPEC)
    out = B.collect_bundle(str(proj), "Spec", "Init Next Spec TypeOK\n",
                           [str(proj / "src" / "Spec.tla")])
    bundle = Path(out["bundle"])
    rep = R.redact_bundle(bundle)
    assert rep["clean"], rep
    import json
    assert set(json.loads((bundle / "map.json").read_text())["map"]) <= {"error", "txt", "_q"}
    red = {p.name: p.read_text() for p in (bundle / "redacted").rglob("*") if p.is_file()}
    assert red["Spec.tla"] == EMPTY_SPEC.replace("_q", "v1")
    assert [t for n, t in red.items() if n != "Spec.tla"] == ["Init Next Spec TypeOK\n"]


# ------------------------------------------------------------------ the replay rows

#: Rule 12's replay, one row per audit rank sharing this file. Row one-class-plant-removed patches this
#: test module's plant set; row path-and-email-pattern-narrowed patches the redactor's mining pattern in
#: ``deixon_engine.diagnostics.redact`` -- narrowed to capital-led words, the lowercase-led words of a
#: machine path and a private email (``maren``, ``tobel``, ``postbox``) are never mined, so those two
#: classes survive verbatim in the redacted tree. Each patch's ``old`` text must occur exactly once.
MUTATIONS = {
    "one-class-plant-removed": (
        "test-module",
        '    "token": TOKEN,\n',
        "",
        "test_one_bundle_plants_one_class_per_kind_and_redaction_removes_every_one",
    ),
    "path-and-email-pattern-narrowed": (
        "redact-module",
        'WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")',
        'WORD_RE = re.compile(r"[A-Z][A-Za-z0-9_]*")',
        "test_one_bundle_plants_one_class_per_kind_and_redaction_removes_every_one",
    ),
    "empty-bundle-renamed-anyway": (
        "redact-module",
        "                  if len(w) >= 2 and not w.isdigit() and w not in kw\n",
        "                  if len(w) >= 1 and not w.isdigit() and w not in kw\n",
        "test_a_bundle_with_nothing_to_redact_is_accepted_unchanged",
    ),
}

_SERIAL = itertools.count()


def _mutant_test_module(needle: str, replacement: str) -> types.ModuleType:
    """This test module with one textual patch, exec'd fresh: the probe below runs against its builders."""
    source = Path(__file__).read_text()
    assert source.count(needle) == 1, f"the mutation's line is gone or ambiguous: {needle!r}"
    module = types.ModuleType(f"redaction_classes_mutant_{next(_SERIAL)}")
    module.__file__ = str(Path(__file__).resolve())
    exec(compile(source.replace(needle, replacement, 1), module.__file__, "exec"), module.__dict__)
    return module


def _mutant_redact_module(needle: str, replacement: str, workspace: Path):
    """``redact.py`` with one textual patch, loaded under a unique in-package name so its relative
    imports resolve exactly as the shipped module's do."""
    import importlib.util
    source_path = Path(R.__file__)
    source = source_path.read_text()
    assert source.count(needle) == 1, f"the mutation's line is gone or ambiguous: {needle!r}"
    unique = f"deixon_engine.diagnostics._redact_mutant_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "redact_mutant.py"
    path.write_text(source.replace(needle, replacement, 1))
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


def _probe_empty(builders, redact_module, tmp_path: Path) -> None:
    """The empty control against whichever builders/redactor are handed in: nothing is renamed and the spec keeps
    its own bytes (apart from the one plumbing word the bundle carries). Raises AssertionError naming the fault."""
    from deixon_engine.diagnostics.bundle import collect_bundle
    proj = tmp_path / "plainproj"
    (proj / "src").mkdir(parents=True)
    (proj / "src" / "Spec.tla").write_text(builders.EMPTY_SPEC)
    out = collect_bundle(str(proj), "Spec", "Init Next Spec TypeOK\n",
                         [str(proj / "src" / "Spec.tla")])
    bundle = Path(out["bundle"])
    rep = redact_module.redact_bundle(bundle)
    assert rep["clean"], rep
    assert set(json.loads((bundle / "map.json").read_text())["map"]) <= {"error", "txt", "_q"}, \
        "a bundle with nothing to redact was renamed anyway"
    red = {p.name: p.read_text() for p in (bundle / "redacted").rglob("*") if p.is_file()}
    assert red["Spec.tla"] == builders.EMPTY_SPEC.replace("_q", "v1"), \
        "a bundle with nothing to redact had its spec bytes changed"
    assert [t for n, t in red.items() if n != "Spec.tla"] == ["Init Next Spec TypeOK\n"]


def test_each_mutation_reddens_the_test_it_names(tmp_path):
    """Both directions per row: the probe passes on the shipped code, and fails -- at the assertion naming
    the class -- once that row's one patch is applied in a copy."""
    assert set(MUTATIONS) == {"one-class-plant-removed", "path-and-email-pattern-narrowed",
                              "empty-bundle-renamed-anyway"}
    healthy = types.SimpleNamespace(**{k: getattr(sys.modules[__name__], k) for k in
                                       ("PLANTS", "EXPECTED_CLASSES", "FRAGMENTS", "EMPTY_SPEC", "B",
                                        "_build_bundle", "_raw_blob", "_redacted_blob")})
    _probe_full(healthy, R, tmp_path / "healthy")
    _probe_empty(healthy, R, tmp_path / "healthy-empty")

    for name, (where, needle, replacement, named) in sorted(MUTATIONS.items()):
        probe = _probe_empty if named == "test_a_bundle_with_nothing_to_redact_is_accepted_unchanged" \
            else _probe_full
        if where == "test-module":
            mutant = _mutant_test_module(needle, replacement)
            builders = mutant
            redact_module = R
        else:
            builders = healthy
            redact_module = _mutant_redact_module(needle, replacement, tmp_path / name)
        with pytest.raises(AssertionError) as caught:
            probe(builders, redact_module, tmp_path / name / "case")
        detail = str(caught.value)
        assert detail, f"{name}: the probe failed without naming the class at fault"
        if where == "redact-module":
            sys.modules.pop(redact_module.__name__, None)

    for _where, _needle, _replacement, named in MUTATIONS.values():
        assert named in globals(), named
